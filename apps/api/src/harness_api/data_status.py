"""What each source of daily prices has given, day by day, and what is missing.

The worker writes a row per source and trading day. The API compares the rows with the exchange
calendar, so a day that nobody asked for shows as a gap too.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import asdict
from datetime import UTC, date, datetime, time, timedelta
from functools import cache
from typing import Any

from harness.calendar import IST, SessionCalendar
from harness_market import MarketCalendar
from harness_market.providers.exchange_files import DailyFile
from harness_market.session import CalendarGap
from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql, sqlite

from harness_api.db import DailyPriceDayRow, Sessions

SAMPLE = "sample"
ANNOUNCEMENTS = "announcements"
"""What companies told NSE. Not prices, but it comes each session evening in the same way."""
SOURCES = (SAMPLE, "nse", "bse")
FILE_FROM = time(18, 0)
"""IST. The exchanges publish a day's file in the evening."""
LATE_FROM = time(8, 0)
"""IST, on the next day. A session without prices by then is late."""

_MAX_GAPS = 100
_MAX_REJECTED = 50


@cache
def _calendar(source: str) -> MarketCalendar:
    return MarketCalendar(exchange=source.upper())


_SAMPLE_DAYS = SessionCalendar(assume_weekdays=True)  # the one that sample prices are made with


def trading_days(source: str, start: date, end: date) -> list[date]:
    """Raises ``CalendarGap`` for a year without a holiday list."""
    if source == SAMPLE:
        return list(_SAMPLE_DAYS.sessions(start, end))
    exchange = "nse" if source == ANNOUNCEMENTS else source
    return list(_calendar(exchange).sessions(start, end))


def due_at(day: date) -> datetime:
    return datetime.combine(day, FILE_FROM, IST)


def late_at(day: date) -> datetime:
    return datetime.combine(day + timedelta(days=1), LATE_FROM, IST)


class PriceDays:
    """The rows of one source."""

    def __init__(self, sessions: Sessions, source: str) -> None:
        self._sessions = sessions
        self._source = source

    async def save(self, files: Iterable[DailyFile]) -> None:
        rows = [
            {
                "source": self._source,
                "day": file.day,
                "status": file.status,
                "rows": len(file.bars),
                "rejected_rows": len(file.rejected),
                "rejected": [asdict(row) for row in file.rejected[:_MAX_REJECTED]],
                "sha256": file.sha256,
                "error": file.error or None,
                "updated_at": datetime.now(UTC),
            }
            for file in files
        ]
        if rows:
            await self._write(rows)

    async def mark(
        self, day: date, status: str, *, rows: int = 0, error: str | None = None
    ) -> None:
        """For a source whose files hold no prices."""
        row = {
            "source": self._source,
            "day": day,
            "status": status,
            "rows": rows,
            "rejected_rows": 0,
            "rejected": [],
            "sha256": None,
            "error": error,
            "updated_at": datetime.now(UTC),
        }
        await self._write([row])

    async def _write(self, rows: list[dict[str, Any]]) -> None:
        async with self._sessions.begin() as session:
            on_postgres = session.get_bind().dialect.name == "postgresql"
            new = (postgresql.insert if on_postgres else sqlite.insert)(DailyPriceDayRow)
            key = ["source", "day"]
            changes = {name: new.excluded[name] for name in rows[0] if name not in key}
            await session.execute(new.on_conflict_do_update(index_elements=key, set_=changes), rows)

    async def status(self, day: date) -> str | None:
        async with self._sessions() as session:
            row = await session.get(DailyPriceDayRow, (self._source, day))
            return None if row is None else row.status

    async def complete(self, start: date, end: date) -> set[date]:
        async with self._sessions() as session:
            found = await session.scalars(
                select(DailyPriceDayRow.day).where(
                    DailyPriceDayRow.source == self._source,
                    DailyPriceDayRow.status == "ok",
                    DailyPriceDayRow.day.between(start, end),
                )
            )
            return set(found)

    async def first(self) -> date | None:
        async with self._sessions() as session:
            first: date | None = await session.scalar(
                select(func.min(DailyPriceDayRow.day)).where(
                    DailyPriceDayRow.source == self._source
                )
            )
            return first


async def sources_with_days(sessions: Sessions) -> set[str]:
    async with sessions() as session:
        return set(await session.scalars(select(DailyPriceDayRow.source).distinct()))


async def daily_status(
    sessions: Sessions, sources: Sequence[str], now: datetime
) -> list[dict[str, Any]]:
    return [await _source_status(sessions, source, now) for source in sources]


async def _source_status(sessions: Sessions, source: str, now: datetime) -> dict[str, Any]:
    row = DailyPriceDayRow
    async with sessions() as session:
        found = await session.execute(
            select(row.day, row.status, row.error, row.updated_at).where(row.source == source)
        )
        days = {day: (status, error, at) for day, status, error, at in found}
        complete = [day for day, (status, _, _) in days.items() if status == "ok"]
        last = await session.get(row, (source, max(complete))) if complete else None

    expected: date | None = None
    gaps: list[dict[str, Any]] = []
    problem = None
    today = now.astimezone(IST).date()
    try:
        ended = [d for d in trading_days(source, today - timedelta(days=14), today)]
        expected = max((day for day in ended if late_at(day) <= now), default=None)
        if days and expected is not None:
            for day in reversed(trading_days(source, min(days), expected)):
                status, error, _ = days.get(day, ("waiting", None, None))
                if status != "ok":
                    gaps.append({"day": day, "status": status, "detail": error})
    except CalendarGap as error:
        problem = str(error)
    return {
        "source": source,
        "synthetic": source == SAMPLE,
        "last_complete_session": None if last is None else last.day,
        "expected_session": expected,
        "late": expected is not None and (last is None or last.day < expected),
        "gap_count": len(gaps),
        "gaps": gaps[:_MAX_GAPS],
        "rows": 0 if last is None else last.rows,
        "rejected_rows": 0 if last is None else last.rejected_rows,
        "rejected": [] if last is None else last.rejected,
        "updated_at": max((at for _, _, at in days.values()), default=None),
        "problem": problem,
    }
