"""The saved lists of daily leads. A day is added once and never changed.

Each row carries the hash of the row before it, as the forecast record does, so a row that was
changed or removed by hand is found.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime

import orjson
from harness.market import MarketDataProvider
from harness_analysis.leads import LeadDay
from sqlalchemy import insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api import schemas
from harness_api.db import LeadDayRow, Sessions

_LOCK = 7_203_120
GENESIS = "0" * 64


@dataclass(frozen=True, slots=True)
class SavedDay:
    list: LeadDay
    recorded_at: datetime


class LeadStore:
    def __init__(
        self, sessions: Sessions, *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._sessions = sessions
        self._clock = clock

    async def save(self, found: LeadDay) -> bool:
        """False when this day was saved before: the first list stands."""
        async with self._sessions.begin() as session:
            await _wait_in_line(session)
            if await _row(session, found.synthetic, found.day) is not None:
                return False
            last = (
                await session.execute(
                    select(LeadDayRow.seq, LeadDayRow.hash).order_by(LeadDayRow.seq.desc()).limit(1)
                )
            ).one_or_none()
            seq, previous = (1, GENESIS) if last is None else (last.seq + 1, last.hash)
            row = {
                "seq": seq,
                "day": found.day,
                "is_sample": found.synthetic,
                "recorded_at": self._clock(),
                "payload": found.model_dump_json(),
            }
            digest = _hash(previous, row)
            await session.execute(
                insert(LeadDayRow), [{**row, "previous_hash": previous, "hash": digest}]
            )
        return True

    async def read(self, synthetic: bool, day: date | None = None) -> SavedDay | None:
        """The list of ``day``, or the newest one."""
        async with self._sessions() as session:
            row = await _row(session, synthetic, day)
        return None if row is None else _saved(row)

    async def all(self, synthetic: bool) -> list[SavedDay]:
        """Every list, oldest day first."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(LeadDayRow).where(LeadDayRow.is_sample == synthetic).order_by(LeadDayRow.day)
            )
            return [_saved(row) for row in rows]

    async def first_broken(self) -> int | None:
        """The number of the first row that was changed, removed or added by hand."""
        previous, count = GENESIS, 0
        async with self._sessions() as session:
            async for row in await session.stream_scalars(
                select(LeadDayRow).order_by(LeadDayRow.seq).execution_options(yield_per=1000)
            ):
                count += 1
                values = {
                    "seq": row.seq,
                    "day": row.day,
                    "is_sample": row.is_sample,
                    "recorded_at": row.recorded_at,
                    "payload": row.payload,
                }
                expected = (count, previous, _hash(previous, values))
                if (row.seq, row.previous_hash, row.hash) != expected:
                    return count
                previous = row.hash
        return None


async def view(
    store: LeadStore, provider: MarketDataProvider, day: date | None = None
) -> schemas.LeadsView:
    """The list of ``day``, or the newest, as people and the assistant read it."""
    synthetic = provider.synthetic
    saved = await store.read(synthetic, day)
    if saved is None:
        return schemas.LeadsView(day=None, synthetic=synthetic)
    unlisted = None
    if day is None:
        newest = await asyncio.to_thread(provider.last_session)
        unlisted = newest if newest > saved.list.day else None
    names = {i.symbol: i.name for i in await asyncio.to_thread(provider.instruments)}
    return schemas.LeadsView(
        day=saved.list.day,
        synthetic=synthetic,
        recorded_at=saved.recorded_at,
        unlisted_day=unlisted,
        leads=[
            schemas.LeadView(
                **lead.model_dump(),
                symbol=(symbol := lead.instrument_id.partition(":")[2]),
                name=names.get(symbol, ""),
            )
            for lead in saved.list.leads
        ],
        issues=list(saved.list.issues),
    )


def _saved(row: LeadDayRow) -> SavedDay:
    return SavedDay(LeadDay.model_validate_json(row.payload), row.recorded_at)


async def _row(session: AsyncSession, synthetic: bool, day: date | None) -> LeadDayRow | None:
    query = select(LeadDayRow).where(LeadDayRow.is_sample == synthetic)
    query = (
        query.order_by(LeadDayRow.day.desc()) if day is None else query.where(LeadDayRow.day == day)
    )
    found: LeadDayRow | None = await session.scalar(query.limit(1))
    return found


async def _wait_in_line(session: AsyncSession) -> None:
    """One writer at a time, until this transaction ends, because each row needs the one before."""
    if session.get_bind().dialect.name == "postgresql":
        await session.execute(text(f"SELECT pg_advisory_xact_lock({_LOCK})"))
    else:
        await session.execute(text("BEGIN IMMEDIATE"))


def _hash(previous: str, row: dict[str, object]) -> str:
    fields = [
        value.astimezone(UTC).isoformat(timespec="microseconds")
        if isinstance(value, datetime)
        else value
        for value in row.values()
    ]
    return hashlib.sha256(previous.encode() + orjson.dumps(fields)).hexdigest()
