"""What each person may change about their own login."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import ColumnElement, delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import Audit
from harness_api.auth import Device, Logins, two_step
from harness_api.context import Caller
from harness_api.db import LoginSessionRow, McpKeyRow, Sessions, UserRow
from harness_api.http import ApiError

_ID = 16  # as many characters of a session's hash as its owner sees


@dataclass(frozen=True, slots=True)
class Setup:
    secret: str
    uri: str


class OwnAccount:
    def __init__(self, sessions: Sessions, audit: Audit, logins: Logins) -> None:
        self._sessions = sessions
        self._audit = audit
        self._logins = logins

    async def user(self, who: Caller) -> UserRow | None:
        """None for the owner and for this machine: their password isn't in the database."""
        return await self._logins.users.find(who.user) if who.user_id else None

    async def _must_be_user(self, who: Caller) -> UserRow:
        user = await self.user(who)
        if user is None or user.id != who.user_id:
            raise ApiError(
                409,
                "conflict",
                "You are signed in with the owner password from the server's settings. It can only "
                "be changed there. Make an account of your own to use this.",
            )
        return user

    async def recovery_codes_left(self, who: Caller) -> int:
        async with self._sessions() as session:
            return await two_step.codes_left(session, who.user_id)

    # --- password -----------------------------------------------------------------------------

    async def change_password(self, who: Caller, current: str, new: str, device: Device) -> str:
        """Ends every session of this person and returns the id of a new one."""
        user = await self._must_be_user(who)
        attempt, last = await self._logins.count_attempt(device.client, user.name)
        users = self._logins.users
        if not await users.right_password(user, current):
            await self._logins.note_refusal("account.refused", device.client, user, last)
            raise ApiError(401, "wrong_password", "Your current password isn't right.")
        await self._logins.forgive(attempt)
        if new == current:
            raise ApiError(422, "invalid_request", "Choose a password that you don't use yet.")
        new_hash = await users.new_hash(user.name, new)
        async with self._sessions.begin() as session:
            if not await users.unchanged(session, user):
                raise ApiError(409, "conflict", "The password was changed just now.")
            await self._audit.add(session, "account.password", target=user.name)
            await session.execute(
                update(UserRow)
                .where(UserRow.id == user.id)
                .values(
                    password_hash=new_hash,
                    password_set_at=datetime.now(UTC),
                    must_change_password=False,
                )
            )
            await users.end_sessions(session, user.id)
            opened = await self._logins.open_session(session, user, device, None)
        self._logins.forget()
        return opened

    # --- sessions -----------------------------------------------------------------------------

    def _mine(self, who: Caller) -> ColumnElement[bool]:
        if who.kind != "session":
            raise ApiError(409, "conflict", "Nobody has to sign in here, so there are no sessions.")
        return (
            LoginSessionRow.user_id == who.user_id
            if who.user_id
            else (LoginSessionRow.user_id.is_(None))
        )

    async def sessions(self, who: Caller) -> list[LoginSessionRow]:
        """The open ones, newest use first."""
        if who.kind != "session":
            return []
        now = datetime.now(UTC)
        query = (
            select(LoginSessionRow)
            .where(
                self._mine(who),
                LoginSessionRow.expires_at > now,
                LoginSessionRow.last_seen_at > now - self._logins.idle,
            )
            .order_by(LoginSessionRow.last_seen_at.desc())
            .limit(100)
        )
        async with self._sessions() as session:
            return list(await session.scalars(query))

    async def end_session(self, who: Caller, session_id: str) -> None:
        if len(session_id) != _ID or not session_id.isalnum():
            raise _no_session()
        which = LoginSessionRow.id_hash.startswith(session_id, autoescape=True)
        if not await self._end(who, which):
            raise _no_session()

    async def end_others(self, who: Caller) -> int:
        """Every session of this person but the one that asks, and the keys of their assistants."""
        return await self._end(who, ~LoginSessionRow.id_hash.startswith(who.session), keys=True)

    async def _end_keys(self, session: AsyncSession, who: Caller) -> int:
        """Whoever had one of the sessions could have made one."""
        ended = await session.scalars(
            delete(McpKeyRow).where(McpKeyRow.owner_id == who.owner).returning(McpKeyRow.id)
        )
        return len(ended.all())

    async def _end(self, who: Caller, which: ColumnElement[bool], *, keys: bool = False) -> int:
        async with self._sessions.begin() as session:
            ended = (
                await session.scalars(
                    delete(LoginSessionRow)
                    .where(self._mine(who), which)
                    .returning(LoginSessionRow.id_hash)
                )
            ).all()
            ended_keys = await self._end_keys(session, who) if keys else 0
            if ended or ended_keys:
                after: dict[str, object] = {"sessions": sorted(id_hash[:8] for id_hash in ended)}
                if ended_keys:
                    after["assistant_keys"] = ended_keys
                await self._audit.add(session, "account.sign_out", after=after)
        self._logins.forget()
        return len(ended)

    # --- two-step sign-in ---------------------------------------------------------------------

    async def begin_two_step(self, who: Caller) -> Setup:
        """A new secret for the authenticator app. It counts once a code from it was right."""
        user = await self._must_be_user(who)
        if two_step.enabled_now(user):
            raise ApiError(409, "conflict", "Two-step sign-in is on already. Turn it off first.")
        secret = two_step.new_secret()
        async with self._sessions.begin() as session:
            await session.execute(
                update(UserRow)
                .where(UserRow.id == user.id, UserRow.totp_enabled_at.is_(None))
                .values(totp_secret=self._logins.seal.close(secret, user.id), totp_last_step=None)
            )
        return Setup(secret, two_step.otpauth_uri(user.name, secret))

    async def confirm_two_step(self, who: Caller, code: str, client: str) -> list[str]:
        """Turn it on, end the sessions and assistant keys made without it, and return recovery
        codes."""
        user = await self._must_be_user(who)
        if two_step.enabled_now(user) or user.totp_secret is None:
            raise ApiError(409, "conflict", "Start the setup of two-step sign-in again.")
        attempt, last = await self._logins.count_attempt(client, user.name)
        secret = self._logins.seal.open(user.totp_secret, user.id)
        codes: list[str] | None = None
        async with self._sessions.begin() as session:
            if await two_step.use_app_code(session, user, secret, code):
                await self._audit.add(session, "account.two_step_on", target=user.name)
                await session.execute(
                    update(UserRow)
                    .where(UserRow.id == user.id)
                    .values(totp_enabled_at=datetime.now(UTC))
                )
                await session.execute(
                    delete(LoginSessionRow).where(
                        self._mine(who), ~LoginSessionRow.id_hash.startswith(who.session)
                    )
                )
                await self._end_keys(session, who)
                codes = await two_step.new_recovery_codes(session, user.id)
        if codes is None:
            await self._logins.note_refusal("account.refused", client, user, last)
            raise ApiError(
                401,
                "wrong_code",
                "That code isn't right. Check that the phone's clock is set by the network.",
            )
        await self._logins.forgive(attempt)
        self._logins.forget()
        return codes

    async def end_two_step(self, who: Caller) -> None:
        user = await self._must_be_user(who)
        async with self._sessions.begin() as session:
            await self._audit.add(session, "account.two_step_off", target=user.name)
            await two_step.turn_off(session, user.id)
        self._logins.forget()

    async def new_recovery_codes(self, who: Caller) -> list[str]:
        user = await self._must_be_user(who)
        if not two_step.enabled_now(user):
            raise ApiError(409, "conflict", "Turn two-step sign-in on first.")
        async with self._sessions.begin() as session:
            await self._audit.add(session, "account.recovery_codes", target=user.name)
            return await two_step.new_recovery_codes(session, user.id)


def public_id(row: LoginSessionRow) -> str:
    return row.id_hash[:_ID]


def _no_session() -> ApiError:
    return ApiError(404, "not_found", "That session has ended already.")
