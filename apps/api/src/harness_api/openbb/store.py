"""The macro series as we know them, with every value that was ever corrected.

``known_at`` is when this app first had a value, which is not when it was published. So the series
are for looking at: a backtest may not use them.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql, sqlite

from harness_api.db import MacroValueRow, Sessions
from harness_api.openbb.client import Point


@dataclass(frozen=True, slots=True)
class Stored:
    points: list[Point]
    known_at: datetime | None
    """When the newest of these was stored."""
    corrected: int
    """Days whose value changed after we had it."""


class MacroStore:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def save(self, series_id: str, points: Sequence[Point]) -> int:
        """Returns how many values are new or changed."""
        if not points:
            return 0
        old = {point.day: point.value for point in (await self.read(series_id)).points}
        now = datetime.now(UTC)
        rows = [
            {"series_id": series_id, "day": point.day, "known_at": now, "value": point.value}
            for point in points
            if old.get(point.day) != point.value
        ]
        if not rows:
            return 0
        async with self._sessions.begin() as session:
            on_postgres = session.get_bind().dialect.name == "postgresql"
            insert = (postgresql.insert if on_postgres else sqlite.insert)(MacroValueRow)
            await session.execute(insert.on_conflict_do_nothing(), rows)
        return len(rows)

    async def read(self, series_id: str, start: date | None = None) -> Stored:
        """The newest value of each day, oldest day first."""
        return (await self.read_many([series_id], start))[series_id]

    async def read_many(
        self, series_ids: Collection[str], start: date | None = None
    ) -> dict[str, Stored]:
        row = MacroValueRow
        place = func.row_number().over(
            partition_by=(row.series_id, row.day), order_by=row.known_at.desc()
        )
        times = func.count().over(partition_by=(row.series_id, row.day))
        query = select(
            row.series_id,
            row.day,
            row.value,
            row.known_at,
            place.label("place"),
            times.label("times"),
        ).where(row.series_id.in_(series_ids))
        if start is not None:
            query = query.where(row.day >= start)
        numbered = query.subquery()
        async with self._sessions() as session:
            found = await session.execute(
                select(numbered)
                .where(numbered.c.place == 1)
                .order_by(numbered.c.series_id, numbered.c.day)
            )
            rows = found.all()
        out = {name: Stored([], None, 0) for name in series_ids}
        for name in out:
            mine = [one for one in rows if one.series_id == name]
            out[name] = Stored(
                [Point(one.day, one.value) for one in mine],
                max((one.known_at for one in mine), default=None),
                sum(one.times > 1 for one in mine),
            )
        return out


__all__ = ["MacroStore", "Stored"]
