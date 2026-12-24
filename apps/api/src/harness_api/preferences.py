"""What a person set up and wants on every computer: layouts, watchlists and the workspace."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.context import Role
from harness_api.db import (
    LayoutRow,
    Sessions,
    SharedLayoutRow,
    UserRow,
    WatchlistRow,
    WorkspaceRow,
)
from harness_api.http import ApiError
from harness_api.schemas import Layout, SharedLayout, WatchlistView, Workspace, WorkspaceView

MOST_LAYOUTS = 30
MOST_SHARED = 100  # in one organisation
_THE_OWNER = ""  # whoever signs in with the password from the settings; no user has this id


def _key(name: str) -> str:
    """Upper and lower case count as the same name."""
    return name.strip().lower()


class LayoutStore:
    """Every call names the person, and touches the layouts of that person alone."""

    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def all(self, user: str) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            owner = await _owner_id(session, user)
            rows = await session.scalars(
                select(LayoutRow.layout)
                .where(LayoutRow.owner == owner)
                .order_by(LayoutRow.name_key)
            )
            return list(rows)

    async def save(self, user: str, layout: Layout) -> None:
        """Replaces the layout of the same name."""
        key = _key(layout.name)
        try:
            async with self._sessions.begin() as session:
                owner = await _owner_id(session, user)
                mine = LayoutRow.owner == owner
                await session.execute(delete(LayoutRow).where(mine, LayoutRow.name_key == key))
                count = await session.scalar(
                    select(func.count()).select_from(LayoutRow).where(mine)
                )
                if (count or 0) >= MOST_LAYOUTS:
                    raise ApiError(
                        409,
                        "conflict",
                        f"There is room for {MOST_LAYOUTS} layouts. Delete one first.",
                    )
                await session.execute(
                    insert(LayoutRow).values(
                        owner=owner,
                        name_key=key,
                        layout=layout.model_dump(mode="json"),
                        updated_at=datetime.now(UTC),
                    )
                )
        except IntegrityError:  # the same name, saved from two computers at one moment
            raise ApiError(409, "conflict", "That layout was just saved elsewhere.") from None

    async def remove(self, user: str, name: str) -> None:
        async with self._sessions.begin() as session:
            owner = await _owner_id(session, user)
            gone = await session.scalar(
                delete(LayoutRow)
                .where(LayoutRow.owner == owner, LayoutRow.name_key == _key(name))
                .returning(LayoutRow.name_key)
            )
        if gone is None:
            raise _no_layout()


class SharedLayoutStore:
    """Copies that everyone in the organisation can open. ``tenancy`` keeps out all others."""

    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def all(self, user: str) -> list[SharedLayout]:
        async with self._sessions() as session:
            owner = await _owner_id(session, user)
            rows = await session.scalars(
                select(SharedLayoutRow).order_by(SharedLayoutRow.name_key, SharedLayoutRow.id)
            )
            return [_shared(row, owner) for row in rows]

    async def share(self, user: str, name: str) -> SharedLayout:
        """Sharing the same one again replaces the copy, which stays the start if it was."""
        key = _key(name)
        try:
            async with self._sessions.begin() as session:
                owner = await _owner_id(session, user)
                layout = await session.scalar(
                    select(LayoutRow.layout).where(
                        LayoutRow.owner == owner, LayoutRow.name_key == key
                    )
                )
                if layout is None:
                    raise _no_layout()
                row = await session.scalar(
                    select(SharedLayoutRow).where(
                        SharedLayoutRow.owner == owner, SharedLayoutRow.name_key == key
                    )
                )
                if row is None:
                    count = await session.scalar(select(func.count()).select_from(SharedLayoutRow))
                    if (count or 0) >= MOST_SHARED:
                        raise ApiError(
                            409,
                            "conflict",
                            f"Your company has shared {MOST_SHARED} layouts, which is the most.",
                        )
                    row = SharedLayoutRow(
                        id=uuid.uuid4().hex, owner=owner, name_key=key, is_start=False
                    )
                    session.add(row)
                row.made_by, row.layout, row.shared_at = user or None, layout, datetime.now(UTC)
                await session.flush()
                return _shared(row, owner)
        except IntegrityError:  # shared from two computers at one moment
            raise ApiError(409, "conflict", "That layout was just shared elsewhere.") from None

    async def remove(self, user: str, role: Role | None, shared_id: str) -> None:
        """Its maker or an admin. The layout it was copied from stays."""
        async with self._sessions.begin() as session:
            row = await session.get(SharedLayoutRow, shared_id)
            if row is None:
                raise _not_shared()
            if role is not Role.ADMIN and row.owner != await _owner_id(session, user):
                raise ApiError(403, "forbidden", "Only its maker or an admin can remove this.")
            await session.execute(delete(SharedLayoutRow).where(SharedLayoutRow.id == shared_id))

    async def start_with(self, shared_id: str | None) -> None:
        """What new people see first. None is the usual screen."""
        async with self._sessions.begin() as session:
            ids = await session.scalars(
                update(SharedLayoutRow)
                .values(is_start=SharedLayoutRow.id == (shared_id or ""))
                .returning(SharedLayoutRow.id)
            )
            if shared_id is not None and shared_id not in ids.all():
                raise _not_shared()


def _shared(row: SharedLayoutRow, owner: str) -> SharedLayout:
    return SharedLayout(
        id=row.id,
        made_by=row.made_by,
        is_mine=row.owner == owner,
        is_start=row.is_start,
        shared_at=row.shared_at,
        layout=Layout.model_validate(row.layout),
    )


def _no_layout() -> ApiError:
    return ApiError(404, "not_found", "There is no layout with that name.")


def _not_shared() -> ApiError:
    return ApiError(404, "not_found", "That layout is not shared any more.")


class WatchlistStore:
    """One list for each person. Every call names the person, and touches theirs alone."""

    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def get(self, user: str) -> WatchlistView:
        async with self._sessions() as session:
            row = await session.get(WatchlistRow, await _owner_id(session, user))
        if row is None:
            return WatchlistView(symbols=None, version=0)
        return WatchlistView(symbols=row.symbols, version=row.version)

    async def save(self, user: str, symbols: list[str], version: int) -> WatchlistView:
        """Only on top of the newest one, so two computers can't undo each other's changes."""
        values = {"symbols": symbols}
        if not await _save_on_top(self._sessions, WatchlistRow, user, version, values):
            raise ApiError(409, "conflict", "Your watchlist was just changed elsewhere.")
        return WatchlistView(symbols=symbols, version=version + 1)


class WorkspaceStore:
    """One for each person: how they arranged the screen, more watchlists and saved screens."""

    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def get(self, user: str) -> WorkspaceView:
        async with self._sessions() as session:
            row = await session.get(WorkspaceRow, await _owner_id(session, user))
        if row is None:
            return WorkspaceView(workspace=None, version=0)
        return WorkspaceView(workspace=Workspace.model_validate(row.workspace), version=row.version)

    async def save(self, user: str, workspace: Workspace, version: int) -> WorkspaceView:
        """Only on top of the newest one, as with the watchlist."""
        values = {"workspace": workspace.model_dump(mode="json")}
        if not await _save_on_top(self._sessions, WorkspaceRow, user, version, values):
            raise ApiError(409, "conflict", "Your workspace was just changed elsewhere.")
        return WorkspaceView(workspace=workspace, version=version + 1)


async def _save_on_top(
    sessions: Sessions,
    table: type[WatchlistRow | WorkspaceRow],
    user: str,
    version: int,
    changed: dict[str, Any],
) -> bool:
    """Whether ``version`` was still the newest. If not, nothing changes."""
    values = changed | {"version": version + 1, "updated_at": datetime.now(UTC)}
    try:
        async with sessions.begin() as session:
            owner = await _owner_id(session, user)
            if version == 0:
                await session.execute(insert(table).values(owner=owner, **values))
                return True
            saved = await session.scalar(
                update(table)
                .where(table.owner == owner, table.version == version)
                .values(**values)
                .returning(table.owner)
            )
            return saved is not None
    except IntegrityError:  # there is one already
        return False


async def _owner_id(session: AsyncSession, user: str) -> str:
    """By id and not by name, so a new user never gets what an earlier one of that name left."""
    if not user:
        return _THE_OWNER
    found = await session.scalar(select(UserRow.id).where(UserRow.name == user))
    if found is None:
        raise ApiError(401, "unauthorized", "Log in or send a valid token.")
    return found
