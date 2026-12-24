"""Publishes saved events on the bus, at least once each and in order.

An event is marked as sent only after the bus has it. If the process stops in between, it goes out
again with the same ``event_id``, and ``harness_api.bus.Consumer`` skips one it has handled.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from prometheus_client import Gauge
from redis.exceptions import RedisError
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from harness_api.bus import Bus
from harness_api.core.envelopes import to_envelope
from harness_api.core.points import reach
from harness_api.db import NEWS, OutboxRow, Sessions
from harness_api.tenancy import across

log = structlog.get_logger("harness_api.outbox")

LAG = Gauge("outbox_lag_seconds", "Age of the oldest saved event that isn't published yet")

_BATCH = 100
_KEEP_SENT = timedelta(days=7)
_LATE_SECONDS = 30.0
_LOCK = 7_203_115


class OutboxRelay:
    def __init__(self, sessions: Sessions, bus: Bus, *, poll_seconds: float = 1.0) -> None:
        self._sessions = sessions
        self._bus = bus
        self._poll = poll_seconds
        self._news = asyncio.Event()
        self._pruned_at = 0.0

    def wake(self) -> None:
        """Call after a commit, so the event doesn't wait for the next look."""
        self._news.set()

    async def run(self, engine: AsyncEngine | None = None) -> None:
        """With ``engine``, PostgreSQL also tells of rows that other processes saved."""
        with across("outbox"):
            await self._run(engine)

    async def _run(self, engine: AsyncEngine | None) -> None:
        pause = self._poll
        while True:
            try:
                async with self._told(engine):
                    while True:
                        self._news.clear()
                        LAG.set(await self.lag())
                        sent = await self.publish()
                        LAG.set(await self.lag())
                        await self._prune()
                        pause = self._poll
                        if sent < _BATCH:
                            await self._wait(pause)
            except (RedisError, SQLAlchemyError, OSError, TimeoutError) as error:
                log.warning("outbox_paused", error=type(error).__name__)
                pause = min(pause * 2, 30.0)
                await self._keep_lag(pause)

    async def _wait(self, seconds: float) -> None:
        try:
            async with asyncio.timeout(seconds):
                await self._news.wait()
        except TimeoutError:
            pass

    async def _keep_lag(self, seconds: float) -> None:
        """Wait, with the metric going on: this is when it matters."""
        until = time.monotonic() + seconds
        while (left := until - time.monotonic()) > 0:
            await asyncio.sleep(min(left, self._poll))
            try:
                LAG.set(await self.lag())
            except (SQLAlchemyError, OSError):
                return

    @asynccontextmanager
    async def _told(self, engine: AsyncEngine | None) -> AsyncIterator[None]:
        if engine is None or engine.dialect.name != "postgresql":
            yield
            return

        def heard(*_: Any) -> None:
            self.wake()

        # Its own connection. If it breaks, the next look at the outbox fails or finds the rows.
        async with engine.connect() as connection:
            driver: Any = (await connection.get_raw_connection()).driver_connection
            await driver.add_listener(NEWS, heard)
            try:
                yield
            finally:
                if not driver.is_closed():
                    await driver.remove_listener(NEWS, heard)

    async def lag(self) -> float:
        """Seconds since the oldest unsent event was saved. 0 when all are sent."""
        with across("outbox"):
            return await self._lag()

    async def _lag(self) -> float:
        async with self._sessions() as session:
            oldest = await session.scalar(
                select(func.min(OutboxRow.created_at)).where(OutboxRow.published_at.is_(None))
            )
        if oldest is None:
            return 0.0
        return max(0.0, (datetime.now(UTC) - oldest).total_seconds())

    async def publish(self) -> int:
        """Send the oldest waiting events of every organisation. Returns how many."""
        with across("outbox"):
            return await self._publish()

    async def _publish(self) -> int:
        async with self._sessions.begin() as session:
            if session.get_bind().dialect.name == "postgresql":
                # One relay at a time keeps the events in order. SKIP LOCKED would let two share
                # the rows, and a later event overtake an earlier one.
                mine = await session.scalar(
                    text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": _LOCK}
                )
                if not mine:
                    return 0
            rows = (
                await session.scalars(
                    select(OutboxRow)
                    .where(OutboxRow.published_at.is_(None))
                    .order_by(OutboxRow.seq)
                    .limit(_BATCH)
                )
            ).all()
            if not rows:
                return 0
            now = datetime.now(UTC)
            lag = (now - rows[0].created_at).total_seconds()
            if lag > _LATE_SECONDS:
                log.warning("outbox_late", seconds=round(lag, 1))
            reach("before_publish")
            for row in rows:
                try:
                    event = to_envelope(row.payload, row.organisation_id)
                except (LookupError, ValueError):
                    # It would fail for ever and hold up all that follow. It stays in domain_events.
                    log.exception("outbox_event_unreadable", id=row.event_id, type=row.type)
                    continue
                await self._bus.publish("orders", event)
            reach("after_publish")
            await session.execute(
                update(OutboxRow)
                .where(OutboxRow.seq.in_([row.seq for row in rows]))
                .values(published_at=now)
            )
            return len(rows)

    async def _prune(self) -> None:
        if self._pruned_at and time.monotonic() - self._pruned_at < 3600:
            return
        async with self._sessions.begin() as session:
            await session.execute(
                delete(OutboxRow).where(OutboxRow.published_at < datetime.now(UTC) - _KEEP_SENT)
            )
        self._pruned_at = time.monotonic()

    async def close(self) -> None:
        await self._bus.close()
