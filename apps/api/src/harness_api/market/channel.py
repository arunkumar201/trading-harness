"""Carries the newest prices from the market process to the others, over Redis Pub/Sub.

Only the newest price of a stock matters, so nothing queues here. While Redis is slow or away the
sender holds one price per stock, and a message that nobody read is not sent again: every message
that says ``all`` has the whole table, and one goes out every two seconds. It also tells a reader
that the market process is alive when no price changes.

Orders, fills, bars and feed events must not get lost, so they never go this way. They belong on
the event bus (issue #40).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import orjson
import structlog
from harness_market import LiveHub, Quote
from prometheus_client import Counter, Histogram
from redis.asyncio import Redis
from redis.exceptions import RedisError

log = structlog.get_logger("harness_api.market.channel")

CHANNEL = "harness:quotes"
_TOGETHER = 0.05  # prices that arrive within this many seconds share a message
_TABLE_EVERY = 2.0
_SILENT_AFTER = 3 * _TABLE_EVERY  # then the connection or the market process is gone
_RETRY_SECONDS = 1.0
_LOST = (RedisError, OSError, TimeoutError)

DROPPED = Counter("quotes_dropped_total", "Prices replaced by a newer one before they were sent")
PUBLISH_SECONDS = Histogram(
    "market_tick_to_publish_seconds",
    "Time from receiving a price until Redis had it",
    buckets=(0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)


def connect(url: str) -> Redis:
    return Redis.from_url(url, socket_timeout=5, socket_connect_timeout=5)


class QuoteSender:
    """Sends what a hub publishes. ``clock`` is the clock of the feed behind that hub."""

    def __init__(self, hub: LiveHub, redis: Redis, clock: Callable[[], datetime]) -> None:
        self.connected = False
        self._hub = hub
        self._redis = redis
        self._clock = clock
        self._listening = hub.subscribe(bars=False)  # from now on, so no price is missed
        self._run = uuid4().hex
        # Sample prices run on a clock of their own while the market is shut.
        self._ahead = (clock() - datetime.now(UTC)).total_seconds()

    async def run(self) -> None:
        """Until cancelled. A lost Redis is tried again every second."""
        next_table, dropped = 0.0, 0
        while True:
            new: list[Quote] = []
            try:
                async with asyncio.timeout(max(next_table - time.monotonic(), 0)):
                    _, _, new, _ = await self._listening.take()
            except TimeoutError:
                pass  # no price changed
            DROPPED.inc(self._listening.dropped - dropped)
            dropped = self._listening.dropped
            table = time.monotonic() >= next_table
            if not (new or table):
                continue
            try:
                await self._redis.publish(
                    CHANNEL, self._message(self._hub.latest.values() if table else new)
                )
            except _LOST as error:
                if self.connected or next_table == 0:
                    log.warning("quotes_not_sent", error=type(error).__name__)
                self.connected, next_table = False, -1.0  # the next message has every price
                await asyncio.sleep(_RETRY_SECONDS)
                continue
            self.connected = True
            if table:
                next_table = time.monotonic() + _TABLE_EVERY
            now = self._clock()
            for quote in new:
                PUBLISH_SECONDS.observe(max((now - quote.received_ts).total_seconds(), 0))
            await asyncio.sleep(_TOGETHER)

    def _message(self, quotes: Iterable[Quote]) -> str:
        encoded = ",".join(self._hub.encode(quote) for quote in quotes)
        return f'{{"run":"{self._run}","ahead":{self._ahead},"quotes":[{encoded}]}}'


class QuoteReader:
    """The newest price of each stock, in memory: ``reader.hub.latest``.

    Subscribe to ``reader.hub`` to hear of changes. Check ``current`` before you rely on a price:
    when the market process or Redis is gone, the last prices stay in the table.
    The reader closes ``redis`` when it ends.
    """

    def __init__(self, redis: Redis, clock: Callable[[], datetime] | None = None) -> None:
        """``clock`` is used until the first message says what time it is for the feed."""
        self.hub = LiveHub()
        self._redis = redis
        self._first_clock = clock or (lambda: datetime.now(UTC))
        self._ahead: timedelta | None = None
        self._run: str | None = None
        self._heard: float | None = None

    @property
    def current(self) -> bool:
        """The market process was heard from in the last six seconds."""
        return self._heard is not None and time.monotonic() - self._heard < _SILENT_AFTER

    def clock(self) -> datetime:
        """The time for the feed, which differs from the real time only for sample prices."""
        if self._ahead is None:
            return self._first_clock()
        return datetime.now(UTC) + self._ahead

    async def run(self) -> None:
        """Until cancelled. A lost connection is made again, and the next table fills the gap."""
        try:
            await self._listen()
        finally:
            await self._redis.aclose()

    async def _listen(self) -> None:
        lost = False
        while True:
            try:
                async with self._redis.pubsub() as channel:
                    await channel.subscribe(CHANNEL)
                    async with asyncio.timeout(_SILENT_AFTER) as silence:
                        async for message in channel.listen():
                            if message["type"] != "message":
                                continue
                            self.receive(message["data"])
                            silence.reschedule(asyncio.get_running_loop().time() + _SILENT_AFTER)
                            if lost:
                                log.info("quotes_back")
                                lost = False
            except _LOST as error:
                if not lost:
                    log.warning("quotes_lost", error=type(error).__name__)
                    lost = True
                await asyncio.sleep(_RETRY_SECONDS)

    def receive(self, data: bytes | str) -> None:
        """Take in one message. One that can't be read is left out: the next table makes up."""
        try:
            message = orjson.loads(data)
            run, ahead = str(message["run"]), timedelta(seconds=message["ahead"])
            quotes = [Quote.from_json(row) for row in message["quotes"]]
            datetime.now(UTC) + ahead  # ``clock`` must not fail later
        except (KeyError, OverflowError, TypeError, ValueError):
            log.warning("quotes_unreadable")
            return
        if run != self._run:  # the market process started again and counts from 1
            self._run = run
            self.hub.latest.clear()
        self._ahead, self._heard = ahead, time.monotonic()
        for quote in quotes:
            known = self.hub.latest.get(quote.instrument)
            if known is None or quote.seq > known.seq:
                self.hub.publish_quote(quote)
