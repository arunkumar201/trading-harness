"""The people who may sign in, and their roles."""

from __future__ import annotations

import asyncio
import os
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import Audit
from harness_api.context import Role
from harness_api.db import LayoutRow, LoginSessionRow, Sessions, UserRow
from harness_api.http import ApiError

_LOOK_EVERY = 5.0


def _hash(password: str) -> str:
    # The second choice of RFC 9106: 64 MB for each check.
    kdf = Argon2id(salt=os.urandom(16), length=32, iterations=3, lanes=4, memory_cost=64 * 1024)
    return kdf.derive_phc_encoded(password.encode())


def _matches(password: str, password_hash: str) -> bool:
    try:
        Argon2id.verify_phc_encoded(password.encode(), password_hash)
    except InvalidKey:
        return False
    return True


class Users:
    """Once there are users, one of them is always an admin. Else nobody could manage them."""

    def __init__(
        self, sessions: Sessions, audit: Audit, *, on_change: Callable[[], None] = lambda: None
    ) -> None:
        self._sessions = sessions
        self._audit = audit
        self._on_change = on_change
        self._exist: bool | None = None
        self._looked = float("-inf")
        self._hashing = asyncio.Semaphore(2)  # each one takes 64 MB

    async def _hashed(self, password: str) -> str:
        async with self._hashing:
            return await asyncio.to_thread(_hash, password)

    async def right_password(self, user: UserRow | None, password: str) -> bool:
        """With no user it does the same work, so the time doesn't tell which names exist."""
        if user is None:
            await self._hashed(password)
            return False
        async with self._hashing:
            return await asyncio.to_thread(_matches, password, user.password_hash)

    async def exist(self) -> bool | None:
        """Whether there are any. None until the database has answered once.

        Used on every request while no password is set, so "no" is remembered for a few seconds.
        """
        recent = time.monotonic() - self._looked <= _LOOK_EVERY
        if self._exist is None or (self._exist is False and not recent):
            try:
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

    async def add(self, name: str, role: Role, password: str) -> UserRow:
        user = UserRow(
            id=uuid.uuid4().hex,
            name=name,
            role=role.value,
            password_hash=await self._hashed(password),
            created_at=datetime.now(UTC),
        )
        try:
            async with self._sessions.begin() as session:
                await self._audit.add(session, "user.add", after=_shown(user))
                values = {c.name: getattr(user, c.name) for c in UserRow.__table__.columns}
                await session.execute(insert(UserRow).values(values))
                await self._keep_an_admin(session, "The first user must be an admin.")
        except IntegrityError:
            raise ApiError(409, "conflict", "There is already a user with that name.") from None
        self._exist = True
        return user

    async def change(self, name: str, *, role: Role | None, password: str | None) -> UserRow:
        """A new role counts from the next request. A new password ends the user's sessions."""
        new_hash = await self._hashed(password) if password is not None else None
        async with self._sessions.begin() as session:
            before = await self._must_get(session, name)
            values: dict[str, Any] = {}
            if role is not None:
                values["role"] = role.value
            if new_hash is not None:
                values["password_hash"] = new_hash
                await self._end_sessions(session, before.id)
            shown = _shown(before)
            after = {**shown, "role": values.get("role", shown["role"])}
            await self._audit.add(
                session,
                "user.change",
                before=shown,
                after={**after, "password_changed": new_hash is not None},
            )
            await session.execute(update(UserRow).where(UserRow.id == before.id).values(values))
            await self._keep_an_admin(session, "This is the last admin. Make another one first.")
        self._on_change()
        changed = await self.find(name)
        if changed is None:
            raise _unknown()
        return changed

    async def remove(self, name: str) -> None:
        async with self._sessions.begin() as session:
            user = await self._must_get(session, name)
            await self._audit.add(session, "user.remove", before=_shown(user))
            await self._end_sessions(session, user.id)
            await session.execute(delete(LayoutRow).where(LayoutRow.owner == user.id))
            await session.execute(delete(UserRow).where(UserRow.id == user.id))
            await self._keep_an_admin(session, "This is the last admin. Make another one first.")
        self._on_change()

    async def unchanged(self, session: AsyncSession, user: UserRow) -> bool:
        """Whether the password that was just checked still counts. Holds the row until commit."""
        now = await session.scalar(
            select(UserRow.password_hash).where(UserRow.id == user.id).with_for_update()
        )
        return now == user.password_hash

    async def _must_get(self, session: AsyncSession, name: str) -> UserRow:
        """The user, held until commit so that nobody else changes the same one meanwhile."""
        user: UserRow | None = await session.scalar(
            select(UserRow).where(UserRow.name == name).with_for_update()
        )
        if user is None:
            raise _unknown()
        return user

    async def _end_sessions(self, session: AsyncSession, user_id: str) -> None:
        await session.execute(delete(LoginSessionRow).where(LoginSessionRow.user_id == user_id))

    async def _keep_an_admin(self, session: AsyncSession, problem: str) -> None:
        """Undo a change that leaves no admin.

        The audit row comes before the change, and its lock puts changes in line. So two admins
        can't each take the other's role at the same moment.
        """
        admins = await session.scalar(
            select(func.count()).select_from(UserRow).where(UserRow.role == Role.ADMIN.value)
        )
        if not admins:
            raise ApiError(409, "conflict", problem)


def _shown(user: UserRow) -> dict[str, str]:
    return {"name": user.name, "role": user.role}


def _unknown() -> ApiError:
    return ApiError(404, "not_found", "There is no user with that name.")
