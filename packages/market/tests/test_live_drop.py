"""A real (not sample) live source on a connection like a WebSocket's, which drops and returns."""

import asyncio
from collections.abc import AsyncIterator, Sequence
from dataclasses import replace
from datetime import datetime, timedelta

from harness_market import InstrumentId, MarketFeed, Quality, Tick
from harness_market.testing import check_tick_source
from market_support import INFY, at, tick


class Wire:
    """One connection at a time. The exchange sends ticks down it, and the test can cut it."""

    name = "wire"
    synthetic = False

    def __init__(self, *, last: Tick) -> None:
        self.last = last  # sent first on each connection, as a snapshot
        self.up = True
        self.connections = 0
        self._inbox: asyncio.Queue[Tick | None] = asyncio.Queue()

    def send(self, message: Tick) -> None:
        self.last = message
        self._inbox.put_nowait(message)

    def cut(self) -> None:
        self.up = False
        self._inbox.put_nowait(None)

    async def stream(self, instruments: Sequence[InstrumentId]) -> AsyncIterator[Tick]:
        if not self.up:
            raise ConnectionRefusedError
        self.connections += 1
        self._inbox = asyncio.Queue()
        yield self.last
        while (message := await self._inbox.get()) is not None:
            yield message
        raise ConnectionResetError


async def until(ready: object) -> None:
    async with asyncio.timeout(10):
        while not ready():  # type: ignore[operator]  # noqa: ASYNC110 - the feed runs beside
            await asyncio.sleep(0.01)


async def test_the_fake_connection_passes_the_source_checks() -> None:
    wire = Wire(last=tick("10:00:00", 100, seq=1))
    await check_tick_source(wire, [INFY], wait=0.05)
    assert wire.connections == 2


async def test_a_drop_makes_prices_old_at_once_and_only_a_fresh_one_makes_them_good() -> None:
    now = [at("10:00:01")]
    wire = Wire(last=tick("10:00:00", 100, seq=1))
    feed = MarketFeed(wire, [INFY], clock=lambda: now[0])
    listener = feed.hub.subscribe()
    await listener.get()
    running = asyncio.create_task(feed.run(tick_every=0.01))
    try:
        await until(lambda: INFY in feed.hub.latest)
        assert feed.quality(INFY) is Quality.OK, "real prices are not marked as made up"
        await listener.get()

        wire.cut()
        await until(lambda: not feed.connected)
        # No time has passed, so this is not the age rule.
        assert feed.quality(INFY) is Quality.STALE and feed.is_stale(INFY)
        (told,) = (await listener.get())["quotes"]
        assert (told["quality"], told["price"]) == ("stale", "100.0000")

        wire.up = True
        await until(lambda: wire.connections == 2 and feed.connected)  # nobody had to step in
        await until(lambda: feed.counts["rejected_duplicate"] == 1)  # the snapshot it had
        assert feed.quality(INFY) is Quality.STALE

        now[0] = at("10:00:05")
        wire.send(tick("10:00:05", 101, seq=2))
        await until(lambda: feed.hub.latest[INFY].price == 101)
        assert feed.quality(INFY) is Quality.OK
    finally:
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)


async def test_a_price_older_than_the_one_on_show_does_not_end_the_old_mark() -> None:
    now = [at("10:00:30")]
    wire = Wire(last=tick("10:00:10", 100, seq=2))
    feed = MarketFeed(wire, [INFY], clock=lambda: now[0])
    running = asyncio.create_task(feed.run(tick_every=0.01))
    try:
        await until(lambda: INFY in feed.hub.latest)
        wire.cut()
        await until(lambda: not feed.connected)
        wire.last, wire.up = tick("10:00:05", 99, seq=1), True  # a late one, never seen
        await until(lambda: feed.counts["accepted"] == 2)
        assert feed.hub.latest[INFY].price == 100
        assert feed.quality(INFY) is Quality.STALE
    finally:
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)


async def test_a_drop_after_the_close_leaves_the_closing_prices_good() -> None:
    now = [at("15:29:59")]
    wire = Wire(last=tick("15:29:59", 100, seq=1))
    feed = MarketFeed(wire, [INFY], clock=lambda: now[0])
    running = asyncio.create_task(feed.run(tick_every=0.01))
    try:
        await until(lambda: INFY in feed.hub.latest)
        now[0] = at("17:00:00")
        wire.cut()
        await until(lambda: not feed.connected)
        assert feed.quality(INFY) is Quality.OK
    finally:
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)


def test_made_up_and_real_prices_are_never_mixed() -> None:
    now: datetime = at("10:00:00") + timedelta(seconds=1)
    real = MarketFeed(Wire(last=tick("10:00:00", 1)), [INFY], clock=lambda: now)
    real.on_tick(replace(tick("10:00:00", 100), synthetic=True))
    assert real.hub.latest == {} and real.counts["rejected_mixed_sample_and_real"] == 1
    assert real.health()["synthetic"] is False
