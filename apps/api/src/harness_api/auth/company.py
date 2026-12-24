"""Signing in with a company's own provider, such as Google Workspace, Okta or Microsoft Entra.

Each organisation's admin enters its provider. ``openid`` talks to it, and this decides whom its
answer signs in: whoever signed in with that identity before, else the account here with the address
that the provider checked, else, only if the admin allowed it, a new viewer or trader. Never an
admin: that takes an admin here. Someone who runs the server always uses a password.

The provider stands in for the password and for nothing else. Two-step sign-in is still asked for,
an account that is turned off stays off, and passwords keep working, so that an admin gets in when
the provider is down.

The browser comes back to a page of ours, which sends the answer on with its own cookie. The ticket
in that cookie never leaves the browser and the app, and state, nonce and PKCE all come from it, so
an answer that somebody else started is worth nothing here.
"""

from __future__ import annotations

import hmac
import re
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import Audit
from harness_api.auth import Device, Logins, Opened, Proof, suspended, two_step, within
from harness_api.auth.openid import LEEWAY, NOT_FOUND, Claims, Client, OpenId, Refused, Ticket
from harness_api.context import Role, caller
from harness_api.db import (
    CompanyIdentityRow,
    CompanyLoginRow,
    CompanyLoginStepRow,
    OrganisationRow,
    Sessions,
    UserRow,
)
from harness_api.http import ApiError
from harness_api.outbound import PublicWeb
from harness_api.schemas import EMAIL
from harness_api.settings import Settings
from harness_api.tenancy import across

STEP_MINUTES = 10
"""How long somebody may take at the provider."""
_NOT_HERE = "Sign in with your name and password here: no company sign-in is set up."
_NO_PROOF = (
    "Your company's sign-in doesn't say when you last proved who you are, and this needs a recent "
    "sign-in. Use your password."
)


@dataclass(frozen=True, slots=True)
class Wanted:
    """What an admin enters."""

    issuer: str
    client_id: str
    secret: str | None  # none: the one that is saved, if there is one
    label: str
    domains: list[str]
    new_role: Role | None
    enabled: bool


class CompanyLogin:
    def __init__(
        self, sessions: Sessions, audit: Audit, logins: Logins, settings: Settings, web: PublicWeb
    ) -> None:
        self._sessions = sessions
        self._audit = audit
        self._logins = logins
        self._openid = OpenId(web)
        self.on = settings.company_sign_in
        self._home = settings.public_url or ""
        self._seal = two_step.Seal(settings.two_step_secret, b"company-login:")
        self._longest = settings.session_hours * 3600

    # --- the admin ----------------------------------------------------------------------------

    def redirect_uri(self, slug: str) -> str:
        """Each organisation has its own, so one provider can't pass for another's."""
        return f"{self._home}/o/{slug}/company"

    async def ours(self) -> CompanyLoginRow | None:
        async with self._sessions() as session:
            found: CompanyLoginRow | None = await session.scalar(select(CompanyLoginRow))
        return found

    async def save(self, wanted: Wanted) -> CompanyLoginRow:
        """Asks the provider for its description first, so that a wrong address shows at once."""
        self._must_be_on()
        if wanted.new_role is Role.ADMIN:
            raise ApiError(422, "invalid_request", "Someone new can't start as an admin.")
        if wanted.new_role is not None and not wanted.domains:
            raise ApiError(
                422,
                "invalid_request",
                "Name your company's e-mail domains first. Without them, anyone with an account at "
                "the provider could join.",
            )
        try:
            provider = await self._openid.discover(wanted.issuer, again=True)
        except Refused as problem:
            raise ApiError(422, "invalid_request", str(problem)) from None
        organisation = caller().organisation_id
        async with self._sessions.begin() as session:
            before = await session.scalar(select(CompanyLoginRow).with_for_update())
            moved = before is not None and before.issuer != provider.issuer
            sealed = before.sealed_secret if before is not None else None
            if wanted.secret is not None:
                sealed = self._seal.close(wanted.secret, organisation)
            elif (
                before is not None
                and sealed is not None
                and (moved or before.client_id != wanted.client_id)
            ):
                # Else an admin who can't read the secret could have it sent somewhere else.
                raise ApiError(
                    422,
                    "invalid_request",
                    "Enter the client secret again, since the provider or the client id changed.",
                )
            values = {
                "issuer": provider.issuer,
                "client_id": wanted.client_id,
                "sealed_secret": sealed,
                "label": wanted.label,
                "domains": wanted.domains,
                "new_role": wanted.new_role.value if wanted.new_role else None,
                "enabled": wanted.enabled,
                "changed_at": datetime.now(UTC),
            }
            hidden = ("sealed_secret", "changed_at")
            shown = {name: value for name, value in values.items() if name not in hidden}
            await self._audit.add(
                session,
                "company.change",
                before={name: getattr(before, name) for name in shown} if before else None,
                after=shown | {"new_secret": wanted.secret is not None},
            )
            if moved:  # nobody there is anybody here
                await session.execute(delete(CompanyIdentityRow))
            if before is None:
                await session.execute(insert(CompanyLoginRow).values(**values))
            else:
                await session.execute(update(CompanyLoginRow).values(**values))
        saved = await self.ours()
        assert saved is not None  # noqa: S101 - just written
        return saved

    async def remove(self) -> None:
        """Passwords go on as they are. Someone who only came through the provider has none."""
        async with self._sessions.begin() as session:
            await self._audit.add(session, "company.remove")
            await session.execute(delete(CompanyIdentityRow))
            await session.execute(delete(CompanyLoginStepRow))
            await session.execute(delete(CompanyLoginRow))

    def _must_be_on(self) -> None:
        if not self.on:
            raise ApiError(409, "conflict", "Company sign-in is turned off on this server.")

    # --- somebody signing in ------------------------------------------------------------------

    async def label(self, slug: str | None) -> str | None:
        """What the button says at this sign-in address, if there is to be one."""
        found = await self._of(slug) if self.on else None
        return found[1].label if found is not None else None

    async def _of(self, slug: str | None) -> tuple[OrganisationRow, CompanyLoginRow] | None:
        organisation = await self._logins.organisations.by_slug(slug)
        if organisation is None or organisation.suspended_at is not None:
            return None
        with within(organisation.id):
            row = await self.ours()
        return (organisation, row) if row is not None and row.enabled else None

    async def start(self, slug: str | None, *, again: bool) -> tuple[str, str]:
        """The provider's address for this browser, and the ticket to keep in its cookie."""
        found = await self._of(slug) if self.on else None
        if found is None:
            raise ApiError(404, "not_found", _NOT_HERE)
        organisation, row = found
        try:
            provider = await self._openid.discover(row.issuer)
        except Refused:
            raise ApiError(
                503,
                "unavailable",
                "Your company's sign-in isn't answering. Try again, or use your password.",
            ) from None
        ticket, now = Ticket(secrets.token_urlsafe(32)), datetime.now(UTC)
        with across("sign_in"):
            async with self._sessions.begin() as session:
                await session.execute(
                    delete(CompanyLoginStepRow).where(CompanyLoginStepRow.expires_at <= now)
                )
        with within(organisation.id):
            async with self._sessions.begin() as session:
                await session.execute(
                    insert(CompanyLoginStepRow).values(
                        id_hash=self._logins.hashed(f"company:{ticket.id}"),
                        issuer=row.issuer,
                        client_id=row.client_id,
                        again=again,
                        created_at=now,
                        expires_at=now + timedelta(minutes=STEP_MINUTES),
                    )
                )
        client = Client(row.client_id, None, self.redirect_uri(organisation.slug))
        return self._openid.address(provider, client, ticket, self._max_age(again)), ticket.id

    def _max_age(self, again: bool) -> int:
        """In seconds. At most as long as a session here may last without a new sign-in."""
        return 0 if again else int(self._longest)

    async def finish(
        self,
        ticket_id: str | None,
        *,
        slug: str,
        code: str,
        state: str,
        issuer: str | None,
        device: Device,
        old_id: str | None,
    ) -> Opened:
        """``code``, ``state`` and ``issuer`` are what the provider sent back with the browser."""
        ticket = Ticket(ticket_id or "")
        step = await self._use(ticket) if ticket_id and self.on else None
        if step is None or not hmac.compare_digest(ticket.state.encode(), state.encode()):
            raise ApiError(
                401,
                "unauthorized",
                "This sign-in took too long, or was started in another browser. Start it again.",
            )
        found = await self._of(slug)
        if found is None:
            raise ApiError(404, "not_found", _NOT_HERE)
        organisation, row = found
        with within(organisation.id):
            if (step.organisation_id, step.issuer, step.client_id) != (
                organisation.id,
                row.issuer,
                row.client_id,
            ):
                raise _refused("The company sign-in was changed meanwhile. Start again.")
            async with self._noted(device):
                claims = await self._claims(row, organisation.slug, ticket, code, issuer)
                proved = _proved(claims, step, self._max_age(step.again))
                user, link = await self._person(row, claims)
                opened = await self._open(row, claims, user, link, Proof(True, proved), device)
        if opened.session is not None and old_id:
            await self._logins.logout(old_id)
        return opened

    async def _use(self, ticket: Ticket) -> CompanyLoginStepRow | None:
        """Deleted by the first who comes with it, right or wrong."""
        with across("sign_in"):
            async with self._sessions.begin() as session:
                step: CompanyLoginStepRow | None = await session.scalar(
                    delete(CompanyLoginStepRow)
                    .where(
                        CompanyLoginStepRow.id_hash == self._logins.hashed(f"company:{ticket.id}")
                    )
                    .returning(CompanyLoginStepRow)
                )
                if step is not None:
                    session.expunge(step)
        return step if step is not None and step.expires_at > datetime.now(UTC) else None

    @asynccontextmanager
    async def _noted(self, device: Device) -> AsyncIterator[None]:
        """A refusal goes in the activity log, as a wrong password does."""
        try:
            yield
        except Refused as problem:
            error = _refused(str(problem))
        except ApiError as problem:
            if problem.status >= 500:
                raise
            error = problem
        else:
            return
        await self._logins.note_refusal("session.company_refused", device.client, None, False)
        raise error

    async def _claims(
        self, row: CompanyLoginRow, slug: str, ticket: Ticket, code: str, issuer: str | None
    ) -> Claims:
        provider = await self._openid.discover(row.issuer)
        if provider.issuer != row.issuer:
            raise Refused(NOT_FOUND)
        # Another provider's answer, sent here to get at its code (RFC 9207).
        if (issuer is not None or provider.names_itself) and issuer != row.issuer:
            raise Refused("The answer came from another sign-in provider. Start again.")
        secret = None
        if row.sealed_secret is not None:
            secret = self._seal.open(row.sealed_secret, row.organisation_id)
        client = Client(row.client_id, secret, self.redirect_uri(slug))
        return await self._openid.redeem(provider, client, ticket, code)

    async def _person(self, row: CompanyLoginRow, claims: Claims) -> tuple[UserRow, bool]:
        """Who it is here, and whether that is still to be written down."""
        known = (
            select(UserRow)
            .join(CompanyIdentityRow, CompanyIdentityRow.user_id == UserRow.id)
            .where(
                CompanyIdentityRow.issuer == row.issuer, CompanyIdentityRow.subject == claims.sub
            )
        )
        async with self._sessions() as session:
            user: UserRow | None = await session.scalar(known)
        if user is not None:
            return user, False
        email = (claims.checked_email or "").strip().lower()
        if not re.fullmatch(EMAIL, email):
            raise Refused(
                "Your company's sign-in didn't confirm an e-mail address for you, so we can't tell "
                "which account is yours. Sign in with your password, or ask an admin."
            )
        if row.domains and email.rpartition("@")[2] not in row.domains:
            raise Refused(f"Addresses like {email} can't sign in here. Ask an admin.")
        user = await self._logins.users.by_email(email)
        if user is None:
            if row.new_role is None:
                raise Refused(
                    f"There is no account for {email} here. Ask an admin to add one, or to put "
                    "this address on yours."
                )
            user = await self._add(claims, email, Role(row.new_role))
        return user, True

    async def _add(self, claims: Claims, email: str, role: Role) -> UserRow:
        """An account with a password that nobody knows. They can choose one with a link."""
        if role is Role.ADMIN:
            raise Refused("Someone new can't start as an admin.")
        users = self._logins.users
        name = _name_from(claims.preferred_username or email)
        for number in ("", *(f"-{count}" for count in range(2, 20))):
            free = f"{name[: 32 - len(number)]}{number}"
            if await users.find(free) is None:
                try:
                    return await users.add(free, role, secrets.token_urlsafe(32), email=email)
                except ApiError as error:
                    if error.code != "plan_limit":
                        raise
                    # Its own words are for an admin.
                    raise Refused(
                        "There is no room for another person now. Ask an admin."
                    ) from None
        raise Refused("No free name was found for you. Ask an admin to add your account.")

    async def _open(
        self,
        row: CompanyLoginRow,
        claims: Claims,
        found: UserRow,
        link: bool,
        proof: Proof,
        device: Device,
    ) -> Opened:
        try:
            async with self._sessions.begin() as session:
                user = await self._as_it_is_now(session, found.id)
                if link:
                    if user.email != found.email:
                        raise Refused("Your account was changed just now. Start again.")
                    await session.execute(
                        insert(CompanyIdentityRow).values(
                            issuer=row.issuer,
                            subject=claims.sub,
                            user_id=user.id,
                            created_at=datetime.now(UTC),
                        )
                    )
                    await self._audit.add(
                        session, "company.connect", target=user.name, after={"user": user.name}
                    )
                if two_step.enabled_now(user):
                    return Opened(step=await self._logins.open_step(session, user, proof))
                new = await self._logins.is_new_device(session, user, device)
                opened = await self._logins.open_session(session, user, device, None, proof)
        except IntegrityError:
            raise Refused(
                "This account belongs to somebody else at your company's sign-in. Ask an admin."
            ) from None
        if new:
            self._logins.on_new_device(user, device)
        return Opened(session=opened)

    async def _as_it_is_now(self, session: AsyncSession, user_id: str) -> UserRow:
        """Held until commit, so that nobody turns the account off while it signs in."""
        user: UserRow | None = await session.scalar(
            select(UserRow).where(UserRow.id == user_id).with_for_update()
        )
        if user is None or user.disabled_at is not None:
            raise ApiError(403, "account_off", "This account is turned off. Ask an admin.")
        if user.operator:
            # An admin here chooses the provider, and must not become who runs the server that way.
            raise Refused("Whoever runs this server signs in with a password.")
        organisation = await session.get(OrganisationRow, user.organisation_id)
        if organisation is None or organisation.suspended_at is not None:
            raise suspended()
        return user


def _name_from(given: str) -> str:
    """A name of the form that ours have, from an address or what they are called there."""
    name = re.sub(r"[^a-z0-9._-]+", "-", given.lower().partition("@")[0]).strip("._-")
    return name[:32] or "someone"


def _refused(why: str) -> ApiError:
    return ApiError(403, "forbidden", why)


def _proved(claims: Claims, step: CompanyLoginStepRow, max_age: int) -> datetime | None:
    """When they proved who they are, if that is recent enough for what was asked."""
    proved = claims.proved_at
    if proved is None:
        if step.again:
            raise Refused(_NO_PROOF)
        return None  # some providers leave it out. It then never counts as a recent sign-in
    oldest = step.created_at - timedelta(seconds=max_age + LEEWAY)
    if proved < oldest:
        raise Refused(
            "Your company's sign-in didn't ask who you are, as it was told to. Use your password."
            if step.again
            else "You signed in at your company too long ago. Sign out there, then start again."
        )
    return proved
