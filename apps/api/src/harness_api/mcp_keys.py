"""Keys with which a person's own AI assistant (Claude, an editor, ...) reads this app over MCP.

A key opens one address, ``/api/v1/mcp``, and only the tools that read. It is shown once, kept as a
keyed hash, runs out on its own, and stops with the account of whoever made it.
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, insert, select, update
from starlette.datastructures import Headers

from harness_api.audit import Audit
from harness_api.auth import Logins, two_step
from harness_api.context import Caller, Role, caller
from harness_api.db import McpKeyRow, Sessions, UserRow
from harness_api.http import ApiError
from harness_api.tenancy import across, current_organisation

PATH = "/api/v1/mcp"
PREFIX = "thmcp_"
LIFE = timedelta(days=90)
MOST_KEYS = 10
_TOUCH_EVERY = timedelta(minutes=1)


class McpKeys:
    def __init__(
        self,
        sessions: Sessions,
        audit: Audit,
        logins: Logins,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sessions = sessions
        self._audit = audit
        self._logins = logins
        self._clock = clock

    # --- the person's own ---------------------------------------------------------------------

    async def view(self) -> dict[str, Any]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(McpKeyRow)
                .where(McpKeyRow.owner_id == caller().owner)
                .order_by(McpKeyRow.created_at)
            )
            return {"path": PATH, "keys": [_shown(row) for row in rows]}

    async def create(self, name: str) -> dict[str, Any]:
        """The only time the key itself can be read."""
        who = self._person()
        key = PREFIX + secrets.token_urlsafe(32)
        now = self._clock()
        row = McpKeyRow(
            id=uuid.uuid4().hex,
            organisation_id=current_organisation(),
            key_hash=self._logins.hashed(key),
            owner_id=who.owner,
            user_id=who.user_id or None,
            name=name,
            created_at=now,
            expires_at=now + LIFE,
        )
        async with self._sessions.begin() as session:
            # The audit row comes first and keeps two of these from running at once.
            await self._audit.add(session, "mcp_key.create", target=row.id, after={"name": name})
            many = await session.scalar(
                select(func.count())
                .select_from(McpKeyRow)
                .where(McpKeyRow.owner_id == who.owner, McpKeyRow.expires_at > now)
            )
            if (many or 0) >= MOST_KEYS:
                raise ApiError(409, "conflict", f"Remove a key first. {MOST_KEYS} is the most.")
            shown = _shown(row)
            await session.execute(
                insert(McpKeyRow).values(
                    {c.key: getattr(row, c.key) for c in McpKeyRow.__table__.columns}
                )
            )
        return {**shown, "key": key, "path": PATH}

    async def revoke(self, key_id: str) -> None:
        who = self._person()
        async with self._sessions.begin() as session:
            await self._audit.add(session, "mcp_key.revoke", target=key_id)
            gone = await session.execute(
                delete(McpKeyRow)
                .where(McpKeyRow.id == key_id, McpKeyRow.owner_id == who.owner)
                .returning(McpKeyRow.id)
            )
            if gone.first() is None:
                raise ApiError(404, "not_found", "There is no key by that id.")

    def _person(self) -> Caller:
        who = caller()
        if not who.is_person:
            raise ApiError(403, "forbidden", "Only a person who is logged in can do this.")
        return who

    # --- an assistant that calls --------------------------------------------------------------

    async def caller_of(self, headers: Headers, client: str) -> Caller:
        """Whoever made the key, with the rights of a viewer. A cookie is never enough here."""
        scheme, _, key = headers.get("authorization", "").partition(" ")
        key = key.strip()
        if scheme.lower() != "bearer" or not key.startswith(PREFIX):
            raise _refused()
        now = self._clock()
        with across("sign_in"):
            async with self._sessions() as session:
                row: McpKeyRow | None = await session.scalar(
                    select(McpKeyRow).where(McpKeyRow.key_hash == self._logins.hashed(key))
                )
                user = None
                if row is not None and row.user_id is not None:
                    user = await session.get(UserRow, row.user_id)
        if row is None or row.expires_at <= now:
            raise _refused()
        if row.user_id is None:
            if not await self._logins.owner_still_signs_in():
                raise _refused()
        elif not self._still_allowed(user):
            raise _refused()
        organisation = await self._logins.organisations.by_id(row.organisation_id)
        if organisation is None or organisation.suspended_at is not None:
            raise _refused()
        if row.last_used_at is None or now - row.last_used_at >= _TOUCH_EVERY:
            with across("sign_in"):
                async with self._sessions.begin() as session:
                    await session.execute(
                        update(McpKeyRow).where(McpKeyRow.id == row.id).values(last_used_at=now)
                    )
        return Caller(
            "mcp",
            client,
            role=Role.VIEWER,
            user=user.name if user else "",
            session=row.id[:8],
            user_id=row.user_id or "",
            organisation_id=row.organisation_id,
        )

    def _still_allowed(self, user: UserRow | None) -> bool:
        if user is None or user.disabled_at is not None or user.must_change_password:
            return False
        must = self._logins.must_have_two_step(user)
        return not must or two_step.enabled_now(user)


def _shown(row: McpKeyRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "created_at": row.created_at,
        "expires_at": row.expires_at,
        "last_used_at": row.last_used_at,
    }


def _refused() -> ApiError:
    return ApiError(
        401,
        "unauthorized",
        "Send a key of yours that still works. You make one under Account.",
        headers={"WWW-Authenticate": "Bearer"},
    )
