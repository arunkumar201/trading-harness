"""Links that let one person in: to join an organisation, or to choose a new password.

There is no e-mail here. The app shows the link once, and whoever made it sends it on. It works once
and for 72 hours. The secret is in the part of the address after ``#``, which a browser never sends,
and only its hash is saved, so neither a log nor a copy of the database opens anything.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import Audit
from harness_api.auth import Logins
from harness_api.context import PLATFORM, Role, acting_as, caller
from harness_api.db import InvitationRow, OrganisationRow, Sessions, UserRow
from harness_api.http import ApiError
from harness_api.tenancy import across

LIFE = timedelta(hours=72)
_KEEP = timedelta(days=30)


@dataclass(frozen=True, slots=True)
class Made:
    id: str
    secret: str
    """Shown once and kept nowhere."""
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class Offer:
    """What a link that still works is for."""

    id: str
    organisation_id: str
    organisation: str
    slug: str
    role: Role | None
    user: str | None


class Invitations:
    def __init__(
        self,
        sessions: Sessions,
        audit: Audit,
        logins: Logins,
        check_seat: Callable[[AsyncSession], Awaitable[None]] | None = None,
    ) -> None:
        """``check_seat`` refuses a link to join when the plan has no seat for one more person."""
        self._sessions = sessions
        self._audit = audit
        self._logins = logins
        self._check_seat = check_seat

    async def invite(self, role: Role) -> Made:
        """For someone new in the caller's organisation."""
        return await self._make({"role": role.value}, {"role": role.value})

    async def reset(self, name: str) -> Made:
        """For someone who can't get in. Their password stays until they choose another."""
        user = await self._logins.users.may_change(name)
        return await self._make({"user_id": user.id}, {"user": user.name})

    async def _make(self, what: dict[str, str], shown: dict[str, str]) -> Made:
        now, secret = datetime.now(UTC), secrets.token_urlsafe(32)
        made = Made(uuid.uuid4().hex, secret, now + LIFE)
        async with self._sessions.begin() as session:
            await self._audit.add(session, "invitation.make", target=made.id, after=shown)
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
                "This link doesn't work. It may have been used or withdrawn, or be older than 72 "
                "hours. Ask for a new one.",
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
                await self._logins.users.change(offer.user, password=password, by_link=use)
            elif name is None or offer.role is None:
                raise ApiError(422, "invalid_request", "Choose a name.")
            else:
                try:
                    await self._logins.users.add(name, offer.role, password, by_link=use)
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


def _open(now: datetime) -> tuple[object, ...]:
    return (
        InvitationRow.used_at.is_(None),
        InvitationRow.withdrawn_at.is_(None),
        InvitationRow.expires_at > now,
    )


def _hash(secret: str) -> str:
    return hashlib.sha256(f"invitation:{secret}".encode()).hexdigest()
