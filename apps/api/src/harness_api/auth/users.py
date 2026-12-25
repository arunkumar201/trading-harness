"""The people who may sign in, and their roles: those of the caller's organisation."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import Audit
from harness_api.auth import two_step
from harness_api.auth.passwords import hash_password, matches, weakness
from harness_api.context import Role, caller
from harness_api.db import (
    AssistantMemoryRow,
    AssistantSettingsRow,
    AssistantSkillRow,
    BrokerConnectionRow,
    CompanyIdentityRow,
    GoalRow,
    GuideRow,
    InvitationRow,
    LayoutRow,
    LoginAttemptRow,
    LoginSessionRow,
    LoginStepRow,
    McpKeyRow,
    Sessions,
    UserRow,
    WatchlistRow,
    WorkspaceRow,
)
from harness_api.http import ApiError
from harness_api.tenancy import across, current_organisation
from harness_api.trader_accounts import close_account_of, open_missing

_LOOK_EVERY = 5.0
KEEP: Any = object()
_LAST_ADMIN = "This is the last admin who can sign in. Make another one first."


class Users:
    """Once there are users, one of them is always an admin. Else nobody could manage them."""

    def __init__(
        self,
        sessions: Sessions,
        audit: Audit,
        *,
        on_change: Callable[[], None] = lambda: None,
        name_hash: Callable[[str], str] = lambda name: name,
        check_seats: Callable[[AsyncSession], Awaitable[None]] | None = None,
    ) -> None:
        """``check_seats`` refuses one person too many for the plan, inside the transaction."""
        self._sessions = sessions
        self._audit = audit
        self._on_change = on_change
        self._name_hash = name_hash
        self._check_seats = check_seats
        self._exist: bool | None = None
        self._looked = float("-inf")
        self._hashing = asyncio.Semaphore(2)  # each one takes 64 MB

    async def hashed(self, password: str) -> str:
        async with self._hashing:
            return await asyncio.to_thread(hash_password, password)

    async def new_hash(self, name: str, password: str) -> str:
        """The hash of a password that someone chose, unless it is among the first guesses."""
        if (problem := weakness(password, name)) is not None:
            raise ApiError(422, "invalid_request", problem)
        return await self.hashed(password)

    async def right_password(self, user: UserRow | None, password: str) -> bool:
        """With no user it does the same work, so the time doesn't tell which names exist."""
        if user is None:
            await self.hashed(password)
            return False
        async with self._hashing:
            return await asyncio.to_thread(matches, password, user.password_hash)

    async def exist(self) -> bool | None:
        """Whether there are any. None until the database has answered once.

        Used on every request while no password is set, so "no" is remembered for a few seconds.
        """
        recent = time.monotonic() - self._looked <= _LOOK_EVERY
        if self._exist is None or (self._exist is False and not recent):
            try:
                with across("sign_in"):  # in any organisation: from then on everyone signs in
                    async with asyncio.timeout(2), self._sessions() as session:
                        found = await session.scalar(select(UserRow.id).limit(1))
                self._exist = found is not None
            except (SQLAlchemyError, OSError, TimeoutError):
                pass  # down, or the table isn't there yet: keep what we knew
            self._looked = time.monotonic()
        return self._exist

    async def find(self, name: str) -> UserRow | None:
        async with self._sessions() as session:
            found: UserRow | None = await session.scalar(
                select(UserRow).where(UserRow.name == name)
            )
        return found

    async def all(self) -> list[UserRow]:
        async with self._sessions() as session:
            return list(await session.scalars(select(UserRow).order_by(UserRow.name)))

    async def session_counts(self, idle_after: datetime) -> dict[str, int]:
        """How many open sessions each user has, by id."""
        now = datetime.now(UTC)
        query = (
            select(LoginSessionRow.user_id, func.count())
            .where(LoginSessionRow.expires_at > now, LoginSessionRow.last_seen_at > idle_after)
            .group_by(LoginSessionRow.user_id)
        )
        async with self._sessions() as session:
            return {str(user): count for user, count in (await session.execute(query)).all()}

    async def add(
        self,
        name: str,
        role: Role,
        password: str,
        *,
        temporary: bool = False,
        email: str | None = None,
        by_link: Callable[[AsyncSession], Awaitable[None]] | None = None,
    ) -> UserRow:
        """``temporary``: someone else chose the password, so the user must change it first.

        ``by_link`` uses up the invitation, in the transaction that makes the account.
        """
        now = datetime.now(UTC)
        user = UserRow(
            id=uuid.uuid4().hex,
            name=name,
            role=role.value,
            password_hash=await self.new_hash(name, password),
            created_at=now,
            password_set_at=now,
            must_change_password=temporary,
            organisation_id=current_organisation(),
            operator=False,
            email=email,
        )
        try:
            async with self._sessions.begin() as session:
                if by_link is not None:
                    await by_link(session)
                after = _shown(user) | ({"temporary_password": True} if temporary else {})
                await self._audit.add(session, "user.add", target=name, after=after)
                values = {c.name: getattr(user, c.name) for c in UserRow.__table__.columns}
                await session.execute(insert(UserRow).values(values))
                await open_missing(session)
                await self._keep_an_admin(session, "The first user must be an admin.")
                if self._check_seats is not None:
                    await self._check_seats(session)
        except IntegrityError as error:
            raise _taken(error) from None
        self._exist = True
        return user

    async def change(
        self,
        name: str,
        *,
        role: Role | None = None,
        password: str | None = None,
        temporary: bool = False,
        disabled: bool | None = None,
        email: str | None = KEEP,
        by_link: Callable[[AsyncSession], Awaitable[None]] | None = None,
    ) -> UserRow:
        """A new role counts from the next request.

        A new password ends the user's sessions, and so does turning the account off. One that
        someone else set, or that came by a link, also ends their broker connections.
        """
        try:
            return await self._change(name, role, password, temporary, disabled, email, by_link)
        except IntegrityError as error:
            raise _taken(error) from None

    async def _change(
        self,
        name: str,
        role: Role | None,
        password: str | None,
        temporary: bool,
        disabled: bool | None,
        email: str | None,
        by_link: Callable[[AsyncSession], Awaitable[None]] | None,
    ) -> UserRow:
        new_hash = await self.new_hash(name, password) if password is not None else None
        async with self._sessions.begin() as session:
            if by_link is not None:
                await by_link(session)
            before = await self._must_get(session, name, by_link=by_link is not None)
            shown = _shown(before)
            after: dict[str, Any] = dict(shown)
            values: dict[str, Any] = {}
            if role is not None:
                values["role"] = after["role"] = role.value
            if disabled is not None and disabled != (before.disabled_at is not None):
                values["disabled_at"] = datetime.now(UTC) if disabled else None
                after["disabled"] = disabled
            if email is not KEEP and email != before.email:
                values["email"] = email
                after["email_changed"] = True  # not the address: every viewer reads the log
                # What was sent to the old address must not open the account any more.
                await self._drop_links(session, before.id)
            if new_hash is not None:
                values["password_hash"] = new_hash
                values["password_set_at"] = datetime.now(UTC)
                values["must_change_password"] = temporary
                # Whoever asked for this may have used up their tries.
                await session.execute(
                    delete(LoginAttemptRow).where(
                        LoginAttemptRow.name_hash == self._name_hash(before.name)
                    )
                )
                if caller().user_id != before.id:
                    await self._drop_brokers(session, before.id)
            if new_hash is not None or disabled:
                await self.end_sessions(session, before.id)
            await self._audit.add(
                session,
                "user.change",
                target=before.name,
                before=shown,
                after={**after, "password_changed": new_hash is not None},
            )
            if values:
                await session.execute(update(UserRow).where(UserRow.id == before.id).values(values))
                await open_missing(session)
            await self._keep_an_admin(session, _LAST_ADMIN)
            if self._check_seats is not None and after["disabled"] < shown["disabled"]:
                await self._check_seats(session)
        return await self._changed(name)

    async def _drop_links(self, session: AsyncSession, user_id: str) -> None:
        await session.execute(
            update(InvitationRow)
            .where(
                InvitationRow.user_id == user_id,
                InvitationRow.used_at.is_(None),
                InvitationRow.withdrawn_at.is_(None),
            )
            .values(withdrawn_at=datetime.now(UTC))
        )

    async def _drop_brokers(self, session: AsyncSession, user_id: str) -> None:
        """A connection is its owner's alone. Whoever gave them a way in could use it."""
        await session.execute(
            delete(BrokerConnectionRow).where(BrokerConnectionRow.owner_id == user_id)
        )

    async def by_email(self, email: str) -> UserRow | None:
        async with self._sessions() as session:
            found: UserRow | None = await session.scalar(
                select(UserRow).where(UserRow.email == email)
            )
        return found

    async def sign_out(self, name: str) -> None:
        """End every session of this user."""
        async with self._sessions.begin() as session:
            user = await self._must_get(session, name)
            await self._audit.add(session, "user.sign_out", target=user.name)
            await self.end_sessions(session, user.id)
        self._on_change()

    async def reset_two_step(self, name: str) -> UserRow:
        """For someone who lost both the phone and the recovery codes."""
        async with self._sessions.begin() as session:
            user = await self._must_get(session, name)
            await self._audit.add(session, "user.two_step_reset", target=user.name)
            await two_step.turn_off(session, user.id)
            await self.end_sessions(session, user.id)
            if caller().user_id != user.id:
                await self._drop_brokers(session, user.id)
        return await self._changed(name)

    async def remove(
        self,
        name: str,
        *,
        action: str = "user.remove",
        first: Callable[[AsyncSession, UserRow], Awaitable[None]] | None = None,
    ) -> None:
        """``first`` runs in the same transaction, and by raising it stops the removal."""
        async with self._sessions.begin() as session:
            user = await self._must_get(session, name)
            await self._audit.add(session, action, target=user.name, before=_shown(user))
            if first is not None:
                await first(session, user)
            await self.end_sessions(session, user.id)
            await two_step.turn_off(session, user.id)
            await session.execute(delete(LayoutRow).where(LayoutRow.owner == user.id))
            await session.execute(delete(WatchlistRow).where(WatchlistRow.owner == user.id))
            await session.execute(delete(WorkspaceRow).where(WorkspaceRow.owner == user.id))
            await session.execute(
                delete(AssistantSettingsRow).where(AssistantSettingsRow.owner == user.id)
            )
            await session.execute(
                delete(AssistantSkillRow).where(AssistantSkillRow.owner == user.id)
            )
            await session.execute(
                delete(AssistantMemoryRow).where(AssistantMemoryRow.owner == user.id)
            )
            await session.execute(delete(GuideRow).where(GuideRow.owner == user.id))
            await session.execute(delete(GoalRow).where(GoalRow.owner_id == user.id))
            # Their brokers end with the login. The keys of their assistants went with the sessions.
            await self._drop_brokers(session, user.id)
            await close_account_of(session, user.id)
            await session.execute(
                delete(CompanyIdentityRow).where(CompanyIdentityRow.user_id == user.id)
            )
            await session.execute(delete(UserRow).where(UserRow.id == user.id))
            await self._keep_an_admin(session, _LAST_ADMIN)
        self._on_change()

    async def _changed(self, name: str) -> UserRow:
        self._on_change()
        changed = await self.find(name)
        if changed is None:
            raise _unknown()
        return changed

    async def unchanged(self, session: AsyncSession, user: UserRow) -> bool:
        """Whether the password that was just checked still counts. Holds the row until commit."""
        now = await session.scalar(
            select(UserRow.password_hash).where(UserRow.id == user.id).with_for_update()
        )
        return now == user.password_hash

    async def may_change(self, name: str) -> UserRow:
        """The user, when the caller may change them."""
        async with self._sessions() as session:
            return await self._must_get(session, name)

    async def name_of(self, user_id: str) -> str | None:
        async with self._sessions() as session:
            found: str | None = await session.scalar(
                select(UserRow.name).where(UserRow.id == user_id)
            )
        return found

    async def set_operator(self, name: str, operator: bool) -> UserRow:
        """Only from the command line. Someone in the first organisation, who then needs two-step
        sign-in."""
        async with self._sessions.begin() as session:
            user = await self._must_get(session, name)
            await self._audit.add(session, "user.operator", target=name, after={"on": operator})
            await session.execute(
                update(UserRow).where(UserRow.id == user.id).values(operator=operator)
            )
        return await self._changed(name)

    async def _must_get(
        self, session: AsyncSession, name: str, *, by_link: bool = False
    ) -> UserRow:
        """The user, held until commit so that nobody else changes the same one meanwhile."""
        user: UserRow | None = await session.scalar(
            select(UserRow).where(UserRow.name == name).with_for_update()
        )
        if user is None:
            raise _unknown()
        who = caller()
        if user.operator and not (who.operator or by_link or who.kind == "system"):
            raise ApiError(403, "forbidden", "Only an operator can change an operator's account.")
        return user

    async def end_sessions(self, session: AsyncSession, user_id: str) -> None:
        """Also a sign-in that waits for its second step, and the keys of their assistants: whoever
        had a session could have made one."""
        await session.execute(delete(McpKeyRow).where(McpKeyRow.user_id == user_id))
        await session.execute(delete(LoginSessionRow).where(LoginSessionRow.user_id == user_id))
        await session.execute(delete(LoginStepRow).where(LoginStepRow.user_id == user_id))

    async def _keep_an_admin(self, session: AsyncSession, problem: str) -> None:
        """Undo a change that leaves no admin.

        The audit row comes before the change, and its lock puts changes in line. So two admins
        can't each take the other's role at the same moment.
        """
        admins = await session.scalar(
            select(func.count())
            .select_from(UserRow)
            .where(UserRow.role == Role.ADMIN.value, UserRow.disabled_at.is_(None))
        )
        if not admins:
            raise ApiError(409, "conflict", problem)


def _shown(user: UserRow) -> dict[str, Any]:
    return {"name": user.name, "role": user.role, "disabled": user.disabled_at is not None}


def _taken(error: IntegrityError) -> ApiError:
    what = "e-mail address" if "email" in str(error.orig) else "name"
    return ApiError(409, "conflict", f"There is already a user with that {what}.")


def _unknown() -> ApiError:
    return ApiError(404, "not_found", "There is no user with that name.")
