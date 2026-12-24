"""What a person set up for themselves and wants on every computer: their saved layouts."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.db import LayoutRow, Sessions, UserRow
from harness_api.http import ApiError
from harness_api.schemas import Layout

MOST_LAYOUTS = 30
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
            raise ApiError(404, "not_found", "There is no layout with that name.")


async def _owner_id(session: AsyncSession, user: str) -> str:
    """By id and not by name, so a new user never gets what an earlier one of that name left."""
    if not user:
        return _THE_OWNER
    found = await session.scalar(select(UserRow.id).where(UserRow.name == user))
    if found is None:
        raise ApiError(401, "unauthorized", "Log in or send a valid token.")
    return found
