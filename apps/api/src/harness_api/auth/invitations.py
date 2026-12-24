"""Links that let one person in: to join an organisation, or to choose a new password.

With a mail server the app sends the link and shows it to nobody else. Without one, or when the
e-mail couldn't be sent, it shows the link once to whoever made it, who sends it on. A link works
once and for 72 hours, or for one if somebody who forgot their password asked for it. The secret is
in the part of the address after ``#``, which a browser never sends, and only its hash is saved, so
neither a log nor a copy of the database opens anything.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import Audit
from harness_api.auth import Logins
from harness_api.context import PLATFORM, Role, acting_as, caller
from harness_api.db import InvitationRow, OrganisationRow, Sessions, UserRow
from harness_api.http import ApiError
from harness_api.mail import Mail
from harness_api.tenancy import across

LIFE = timedelta(hours=72)
FORGOT_LIFE = timedelta(hours=1)
_FORGOT_AN_HOUR = 3
_MAILS_AN_HOUR = 100
_KEEP = timedelta(days=30)
_FORGOT = "forgot"


@dataclass(frozen=True, slots=True)
class Made:
    id: str
    secret: str | None
    """Shown once and kept nowhere. None when it went by e-mail, so that only its reader has it."""
    expires_at: datetime
    sent_to: str | None = None
    mail_failed: bool = False


@dataclass(frozen=True, slots=True)
class Offer:
    """What a link that still works is for."""

    id: str
    organisation_id: str
    organisation: str
    slug: str
    role: Role | None
    user: str | None
    email: str | None = None


class Invitations:
    def __init__(
        self,
        sessions: Sessions,
        audit: Audit,
        logins: Logins,
        mail: Mail,
        check_seat: Callable[[AsyncSession], Awaitable[None]] | None = None,
    ) -> None:
        """``check_seat`` refuses a link to join when the plan has no seat for one more person."""
        self._sessions = sessions
        self._audit = audit
        self._logins = logins
        self._mail = mail
        self._check_seat = check_seat

    async def invite(self, role: Role, email: str | None = None) -> Made:
        """For someone new in the caller's organisation. The account gets the address."""
        if email is not None and await self._logins.users.by_email(email) is not None:
            raise ApiError(409, "conflict", "There is already a user with that e-mail address.")
        mailed = await self._may_mail(email)
        shown = {"role": role.value} | ({"mailed": True} if mailed else {})
        made = await self._make({"role": role.value, "email": email}, shown)
        if email is None or not mailed:
            return made
        name = await self._organisation_name()
        return _sent(
            made,
            email,
            await self._mail.invitation(email, name, str(made.secret), made.expires_at),
        )

    async def reset(self, name: str) -> Made:
        """For someone who can't get in. Their password stays until they choose another."""
        user = await self._logins.users.may_change(name)
        mailed = await self._may_mail(user.email)
        shown = {"user": user.name} | ({"mailed": True} if mailed else {})
        made = await self._make({"user_id": user.id}, shown)
        if user.email is None or not mailed:
            return made
        return _sent(made, user.email, await self._send_reset(user, user.email, made))

    async def _may_mail(self, email: str | None) -> bool:
        """An admin's account must not turn our mail server into a source of junk."""
        if email is None or not self._mail.on:
            return False
        lately = datetime.now(UTC) - timedelta(hours=1)
        made = select(func.count()).select_from(InvitationRow)
        async with self._sessions() as session:
            count = await session.scalar(made.where(InvitationRow.created_at > lately)) or 0
        if count >= _MAILS_AN_HOUR:
            raise ApiError(
                429,
                "too_many_requests",
                "Too many links were made in the last hour. Try again later.",
                headers={"Retry-After": "3600"},
            )
        return True

    async def _send_reset(self, user: UserRow, email: str, made: Made) -> bool:
        return await self._mail.new_password(
            email, user.name, await self._organisation_name(), str(made.secret), made.expires_at
        )

    async def _organisation_name(self) -> str:
        found = await self._logins.organisations.by_id(caller().organisation_id)
        return found.name if found is not None else ""

    # --- somebody who forgot their password ---------------------------------------------------

    async def forgot(self, who: str, slug: str | None, client: str) -> None:
        """Counts the try and leaves the rest for later. So neither the answer nor the time it
        takes says whether there is such an account, or such an organisation."""
        if not self._mail.on:
            raise ApiError(
                409, "conflict", "This server sends no e-mail. Ask an admin for a new password."
            )
        # Counted apart from the sign-ins, so that nobody can lock those with it.
        with acting_as(replace(caller(), organisation_id=_FORGOT)):
            name = f"{_FORGOT}:{slug or ''}/{who}"
            await self._logins.count_attempt(f"{_FORGOT}:{client}"[:64], name)
        self._mail.later(self._forgot(who, slug))

    async def _forgot(self, who: str, slug: str | None) -> None:
        organisation = await self._logins.organisations.by_slug(slug)
        if organisation is None or organisation.suspended_at is not None:
            return
        with acting_as(replace(caller(), organisation_id=organisation.id)):
            users = self._logins.users
            user = await (users.by_email(who) if "@" in who else users.find(who))
            # An operator runs the server, and gets a new password there. See ``auth.__main__``.
            if user is None or user.email is None or user.disabled_at is not None or user.operator:
                return
            lately = datetime.now(UTC) - timedelta(hours=1)
            asked = (
                select(func.count())
                .select_from(InvitationRow)
                .where(InvitationRow.user_id == user.id, InvitationRow.created_at > lately)
            )
            async with self._sessions() as session:
                if (await session.scalar(asked) or 0) >= _FORGOT_AN_HOUR:
                    return
            shown = {"user": user.name, "mailed": True}
            made = await self._make({"user_id": user.id}, shown, FORGOT_LIFE)
            await self._send_reset(user, user.email, made)

    async def _make(
        self, what: dict[str, str | None], shown: Mapping[str, object], life: timedelta = LIFE
    ) -> Made:
        now, secret = datetime.now(UTC), secrets.token_urlsafe(32)
        made = Made(uuid.uuid4().hex, secret, now + life)
        async with self._sessions.begin() as session:
            await self._audit.add(session, "invitation.make", target=made.id, after=dict(shown))
            if "role" in what and self._check_seat is not None:
                await self._check_seat(session)
            await session.execute(
                delete(InvitationRow).where(InvitationRow.expires_at < now - _KEEP)
            )
            if "user_id" in what:  # the newest link for a password is the only one
                await session.execute(
                    update(InvitationRow)
                    .where(InvitationRow.user_id == what["user_id"], *_open(now))
                    .values(withdrawn_at=now)
                )
            elif what.get("email"):  # so is the newest one to an address: made again, sent again
                await session.execute(
                    update(InvitationRow)
                    .where(InvitationRow.email == what["email"], *_open(now))
                    .values(withdrawn_at=now)
                )
            await session.execute(
                insert(InvitationRow).values(
                    id=made.id,
                    secret_hash=_hash(secret),
                    made_by=caller().actor[:64],
                    created_at=now,
                    expires_at=made.expires_at,
                    **what,
                )
            )
        return made

    async def waiting(self) -> list[tuple[InvitationRow, str | None]]:
        """The links of the caller's organisation that still work, each with whose password it is
        for."""
        query = (
            select(InvitationRow, UserRow.name)
            .outerjoin(UserRow, UserRow.id == InvitationRow.user_id)
            .where(*_open(datetime.now(UTC)))
            .order_by(InvitationRow.created_at.desc())
        )
        async with self._sessions() as session:
            return [(row, name) for row, name in (await session.execute(query)).all()]

    async def withdraw(self, invitation_id: str) -> None:
        now = datetime.now(UTC)
        async with self._sessions.begin() as session:
            await self._audit.add(session, "invitation.withdraw", target=invitation_id)
            gone = await session.scalar(
                update(InvitationRow)
                .where(InvitationRow.id == invitation_id, *_open(now))
                .values(withdrawn_at=now)
                .returning(InvitationRow.id)
            )
            if gone is None:  # and with it the audit row
                raise ApiError(404, "not_found", "That link doesn't work any more.")

    # --- whoever has the link -----------------------------------------------------------------

    async def look(self, secret: str, client: str) -> Offer:
        """What the link is for. Wrong ones count as sign-in tries."""
        with acting_as(replace(caller(), organisation_id=PLATFORM)):
            attempt, _ = await self._logins.count_attempt(client, None)
        offer = await self._find(secret)
        if offer is None:
            raise ApiError(
                404,
                "not_found",
                "This link doesn't work. It may have been used or withdrawn, or have run "
                "out. Ask for a new one.",
            )
        await self._logins.forgive(attempt)
        return offer

    async def _find(self, secret: str) -> Offer | None:
        now = datetime.now(UTC)
        with across("invitation"):
            async with self._sessions() as session:
                found = (
                    await session.execute(
                        select(InvitationRow, OrganisationRow)
                        .join(OrganisationRow, OrganisationRow.id == InvitationRow.organisation_id)
                        .where(
                            InvitationRow.secret_hash == _hash(secret),
                            OrganisationRow.suspended_at.is_(None),
                            *_open(now),
                        )
                    )
                ).first()
        if found is None:
            return None
        row, organisation = found
        user = None
        if row.user_id is not None:
            with acting_as(replace(caller(), organisation_id=organisation.id)):
                user = await self._logins.users.name_of(row.user_id)
            if user is None:  # the person was removed since
                return None
        return Offer(
            row.id,
            organisation.id,
            organisation.name,
            organisation.slug,
            Role(row.role) if row.role else None,
            user,
            row.email,
        )

    async def accept(self, secret: str, name: str | None, password: str, client: str) -> Offer:
        """Make the account, or give it the new password. The link is used up with it."""
        offer = await self.look(secret, client)

        async def use(session: AsyncSession) -> None:
            now = datetime.now(UTC)
            used = await session.scalar(
                update(InvitationRow)
                .where(InvitationRow.id == offer.id, *_open(now))
                .values(used_at=now)
                .returning(InvitationRow.id)
            )
            if used is None:  # by somebody else with the same link, a moment ago
                raise ApiError(409, "conflict", "This link was just used. Ask for a new one.")
            await self._audit.add(
                session, "invitation.use", target=offer.id, after={"user": offer.user or name}
            )

        with acting_as(replace(caller(), organisation_id=offer.organisation_id)):
            if offer.user is not None:
                user = await self._logins.users.change(offer.user, password=password, by_link=use)
                if user.email is not None:
                    self._mail.later(
                        self._mail.password_changed(
                            user.email, user.name, offer.organisation, offer.slug
                        )
                    )
            elif name is None or offer.role is None:
                raise ApiError(422, "invalid_request", "Choose a name.")
            else:
                try:
                    await self._logins.users.add(
                        name, offer.role, password, email=offer.email, by_link=use
                    )
                except ApiError as error:
                    if error.code != "plan_limit":
                        raise
                    # Its own words are for an admin, and nobody is in here yet.
                    raise ApiError(
                        403,
                        "plan_limit",
                        f"{offer.organisation} has no room for another person now. Ask whoever "
                        "sent you this link. It still works until it runs out.",
                    ) from None
        return offer


def _open(now: datetime) -> tuple[ColumnElement[bool], ...]:
    return (
        InvitationRow.used_at.is_(None),
        InvitationRow.withdrawn_at.is_(None),
        InvitationRow.expires_at > now,
    )


def _sent(made: Made, email: str, sent: bool) -> Made:
    """Shown to the admin only when nobody else has it."""
    return replace(made, secret=None, sent_to=email) if sent else replace(made, mail_failed=True)


def _hash(secret: str) -> str:
    return hashlib.sha256(f"invitation:{secret}".encode()).hexdigest()
