"""Publishes saved events to a Redis stream, at least once each.

An event is marked as sent only after Redis has it. If the process stops in between, it goes out
again, so a consumer must remember the ``event_id`` values it has handled.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime, timedelta

import orjson
import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import SQLAlchemyError

from harness_api.db import OutboxRow, Sessions

log = structlog.get_logger("harness_api.outbox")

STREAM = "harness:events"
_BATCH = 100
_KEEP_IN_STREAM = 100_000
_KEEP_SENT = timedelta(days=7)
_LATE_SECONDS = 30.0
_LOCK = 7_203_115


class OutboxRelay:
    def __init__(self, sessions: Sessions, redis: Redis, *, poll_seconds: float = 1.0) -> None:
        self._sessions = sessions
        self._redis = redis
        self._poll = poll_seconds
        self._news = asyncio.Event()
        self._pruned_at = 0.0

    def wake(self) -> None:
        """Call after a commit, so the event doesn't wait for the next look."""
        self._news.set()

    async def run(self) -> None:
        pause = self._poll
        while True:
            self._news.clear()
            try:
                sent = await self.publish()
                await self._prune()
                pause = self._poll
            except (RedisError, SQLAlchemyError, OSError, TimeoutError) as error:
                log.warning("outbox_paused", error=type(error).__name__)
                pause = min(pause * 2, 30.0)
                await asyncio.sleep(pause)
                continue
            if sent < _BATCH:
                try:
                    async with asyncio.timeout(pause):
                        await self._news.wait()
                except TimeoutError:
                    pass

    async def publish(self) -> int:
        """Send the oldest waiting events. Returns how many."""
        async with self._sessions.begin() as session:
            if session.get_bind().dialect.name == "postgresql":
                # One relay at a time keeps the events in order.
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
            async with self._redis.pipeline(transaction=False) as pipe:
                for row in rows:
                    pipe.xadd(
                        STREAM,
                        {
                            "event_id": row.event_id,
                            "type": row.type,
                            "data": orjson.dumps(row.payload),
                        },
                        maxlen=_KEEP_IN_STREAM,
                        approximate=True,
                    )
                await pipe.execute()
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
        await self._redis.aclose()
