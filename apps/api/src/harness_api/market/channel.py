"""Carries the newest prices from the market process to the others, over Redis Pub/Sub.

Only the newest price of a stock matters, so nothing queues here. While Redis is slow or away the
sender holds one price per stock, and a message that nobody read is not sent again: every message
that says ``all`` has the whole table, and one goes out every two seconds. It also tells a reader
that the market process is alive when no price changes. Sample and real prices have a channel each,
so that a reader of one never hears the other.

Orders, fills, bars and feed events must not get lost, so they never go this way. They belong on
the event bus (issue #40). A reader builds the bars that a chart shows from the prices it got, so
their highs and lows can miss a price that was replaced within 0.005 seconds.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Collection, Iterable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import orjson
import structlog
from harness_market import (
    BarBuilder,
    InstrumentId,
    LiveHub,
    MarketCalendar,
    Phase,
    Quality,
    Quote,
    Tick,
)
from harness_market.quality import Accepted
from harness_market.session import IST, CalendarGap
from prometheus_client import Counter, Histogram
from redis.asyncio import Redis
from redis.exceptions import RedisError

log = structlog.get_logger("harness_api.market.channel")

CHANNEL = "harness:quotes"  # sample prices
REAL_CHANNEL = "harness:quotes:real"
_TOGETHER = 0.005
"""Prices that arrive within this many seconds of the last message share the next one. After a quiet
moment a price goes out at once."""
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
    """Sends what a hub publishes. ``clock``, ``is_stale`` and ``synthetic`` are those of the feed
    behind it."""

    def __init__(
        self,
        hub: LiveHub,
        redis: Redis,
        clock: Callable[[], datetime],
        is_stale: Callable[[InstrumentId], bool] = lambda _: False,
        synthetic: bool = True,
    ) -> None:
        self.connected = False
        self._channel = CHANNEL if synthetic else REAL_CHANNEL
        self._hub = hub
        self._redis = redis
        self._clock = clock
        self._is_stale = is_stale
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
                message = self._table() if table else self._message(new)
                await self._redis.publish(self._channel, message)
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

    def _table(self) -> str:
        stale = [who for who in self._hub.latest if self._is_stale(who)]
        return self._message(self._hub.latest.values(), stale)

    def _message(self, quotes: Iterable[Quote], stale: Collection[str] = ()) -> str:
        """``stale``: every price that has grown old. Only a message with the whole table says."""
        encoded = ",".join(self._hub.encode(quote) for quote in quotes)
        old = orjson.dumps(list(stale)).decode()
        return f'{{"run":"{self._run}","ahead":{self._ahead},"stale":{old},"quotes":[{encoded}]}}'


class QuoteReader:
    """The newest price of each stock, in memory: ``reader.hub.latest``.

    Subscribe to ``reader.hub`` to hear of changes. Check ``current`` before you rely on a price:
    when the market process or Redis is gone, the last prices stay in the table.
    The reader closes ``redis`` when it ends.
    """

    def __init__(
        self, redis: Redis, clock: Callable[[], datetime] | None = None, *, synthetic: bool = True
    ) -> None:
        """``clock`` is used until the first message says what time it is for the feed.
        ``synthetic`` says whether to hear the sample prices or the real ones."""
        self._channel = CHANNEL if synthetic else REAL_CHANNEL
        self.hub = LiveHub()
        self.builder = BarBuilder()
        """Today's one-minute bars, from the prices heard since this reader started."""
        self._calendar = MarketCalendar()
        self._stale: set[InstrumentId] = set()
        self._dropped: datetime | None = None  # since when the market process has had no source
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

    def quality(self, instrument: InstrumentId) -> Quality:
        """How far the latest price can be trusted now."""
        quote = self.hub.latest.get(instrument)
        if quote is None or not self.current or instrument in self._stale:
            return Quality.STALE
        return quote.quality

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
                    await channel.subscribe(self._channel)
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
                if self._heard is not None:  # the bars since then may miss trades
                    silent = timedelta(seconds=time.monotonic() - self._heard)
                    self.builder.lose(self.clock() - silent)
                await asyncio.sleep(_RETRY_SECONDS)

    def receive(self, data: bytes | str) -> None:
        """Take in one message. One that can't be read is left out: the next table makes up."""
        try:
            message = orjson.loads(data)
            run, ahead = str(message["run"]), timedelta(seconds=message["ahead"])
            # The whole table comes every two seconds. Most of it is known, and reading thousands
            # of prices again would hold up the new ones.
            latest = self.hub.latest if run == self._run else {}
            quotes = [
                Quote.from_json(row)
                for row in message["quotes"]
                if (old := latest.get(row["instrument"])) is None or row["seq"] > old.seq
            ]
            stale = {InstrumentId(name) for name in message["stale"]}
            datetime.now(UTC) + ahead  # ``clock`` must not fail later
        except (KeyError, OverflowError, TypeError, ValueError):
            log.warning("quotes_unreadable")
            return
        self._ahead, self._heard = ahead, time.monotonic()
        now = self.clock()
        if run != self._run:  # the market process started again and counts from 1
            self._run = run
            self.hub.latest.clear()
            self._stale.clear()
            self._dropped = None
            self.builder = BarBuilder()
            self.builder.watch_from(now)
            self.builder.lose(now)  # its first minute began before
        self.builder.recover(now)
        for quote in quotes:
            known = self.hub.latest.get(quote.instrument)
            if known is None or quote.seq > known.seq:
                self.hub.publish_quote(quote)
                self._stale.discard(quote.instrument)
                self._to_bars(quote, now)
        self._stale |= stale

    def _to_bars(self, quote: Quote, now: datetime) -> None:
        """A stale quote says that the source dropped: no trade, and trades may be missed until
        the next good one."""
        if quote.quality is Quality.STALE:
            if self._dropped is None:
                self._dropped = now
                self.builder.mark_gap(now, now)  # the open bar says so during the outage too
            return
        if self._dropped is not None:
            self.builder.mark_gap(self._dropped, max(self._dropped, quote.exchange_ts))
            self._dropped = None
        self._add_to_bars(quote)

    def _add_to_bars(self, quote: Quote) -> None:
        try:
            session = self._calendar.session(
                quote.exchange_ts.astimezone(IST).date(),
                closing_auction=quote.phase is Phase.CLOSING_AUCTION,
            )
        except CalendarGap:
            return
        if session is None:
            return
        # The rise in the day's volume counts the trades whose prices were skipped, too.
        tick = Tick(
            instrument=quote.instrument,
            price=quote.price,
            quantity=0,
            exchange_ts=quote.exchange_ts,
            received_ts=quote.received_ts,
            source=quote.source,
            day_volume=quote.day_volume,
        )
        for made in self.builder.add(tick, Accepted(session, quote.phase, quote.flags)):
            if made.kind == "correction":  # for the screens. Closed bars have no listener here
                self.hub.publish_bar(made)
