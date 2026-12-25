"""Prices during the day for the tests of ``core``.

The test is the market process: it sends sample prices over Redis, and ``core`` hears them and fills
its waiting orders as the app does, with ``PRACTICE_FILLS``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import httpx
from fastapi import FastAPI
from harness_api.core.service import Core
from harness_api.market.channel import CHANNEL
from harness_market import Flag, InstrumentId, Phase, Quality, Quote
from redis.asyncio import Redis


class Market:
    """The newest price of each stock, and a way to send them all, as the market process does."""

    def __init__(self, redis_url: str) -> None:
        self._redis = Redis.from_url(redis_url)
        self._run = uuid4().hex
        self._number = 0
        self.table: dict[str, Quote] = {}
        self.sent: set[tuple[str, datetime, Decimal]] = set()
        """Symbol, time and price of everything that was ever sent."""

    def price(
        self,
        symbol: str,
        price: Decimal,
        at: datetime,
        *,
        quality: Quality = Quality.SIMULATED,
        flags: frozenset[Flag] = frozenset({Flag.SYNTHETIC}),
        phase: Phase = Phase.CONTINUOUS,
    ) -> None:
        """A new price in the table. ``core`` hears it with the next ``publish``."""
        self._number += 1
        self.table[symbol] = Quote(
            instrument=InstrumentId.of(symbol),
            price=price,
            exchange_ts=at,
            received_ts=at,
            phase=phase,
            source="sample",
            day_volume=1,
            flags=flags,
            seq=self._number,
            quality=quality,
        )

    async def publish(
        self, http: httpx.AsyncClient, now: datetime, *, stale: Iterable[str] = ()
    ) -> None:
        """Send the whole table. Returns once ``core`` has it, shows ``now`` and has looked."""
        ahead = (now - datetime.now(UTC)).total_seconds()
        message = json.dumps(
            {
                "run": self._run,
                "ahead": ahead,
                "stale": [InstrumentId.of(symbol) for symbol in stale],
                "quotes": [quote.as_json() for quote in self.table.values()],
            }
        )
        self.sent.update((s, q.received_ts, q.price) for s, q in self.table.items())
        for _ in range(20):  # again, while a new core isn't listening yet
            await self._redis.publish(CHANNEL, message)
            reply = await http.post("/test/heard", params={"ahead": ahead, "now": now.isoformat()})
            reply.raise_for_status()
            if reply.json()["heard"]:
                return
        raise AssertionError("core didn't hear the prices")

    async def close(self) -> None:
        await self._redis.aclose()


async def _soon(true: Callable[[], bool], seconds: float) -> bool:
    deadline = asyncio.get_running_loop().time() + seconds
    while not true():
        if asyncio.get_running_loop().time() > deadline:
            return False
        await asyncio.sleep(0.005)
    return True


def watch_looks(app: FastAPI, core: Core, set_now: Callable[[datetime], None]) -> None:
    """In the ``core`` process: adds ``POST /test/heard``, which ``Market.publish`` waits on.

    The clock moves only after the prices are heard. The other way round, an old price would look
    new for a moment, because its age is measured on the feed's clock.
    """
    looks = {"started": 0, "done": 0}
    match = core.paper.match

    async def counted() -> None:
        looks["started"] += 1
        number = looks["started"]
        await match()
        looks["done"] = number

    core.paper.match = counted  # type: ignore[method-assign]

    @app.post("/test/heard")
    async def heard(ahead: float, now: datetime) -> dict[str, bool]:
        assert core.paper.trades is not None, "core hears no live prices"
        reader = core.paper.trades._feed  # type: ignore[attr-defined]
        if not await _soon(lambda: reader._ahead == timedelta(seconds=ahead), 0.5):
            return {"heard": False}
        set_now(now)
        started = looks["started"]
        assert await _soon(lambda: looks["done"] > started, 10), "core doesn't look for fills"
        return {"heard": True}
