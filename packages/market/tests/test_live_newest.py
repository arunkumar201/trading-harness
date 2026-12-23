"""The newest price always arrives, and the feed comes back by itself after an outage."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from harness_market import Flag, InstrumentId, LiveHub, MarketFeed, Quality, Quote, Tick
from harness_market.session import Phase
from hypothesis import given
from hypothesis import strategies as st
from market_support import INFY, TCS, at, tick

STOCKS = [INFY, TCS, InstrumentId("NSE:WIPRO")]


def quote(instrument: InstrumentId, seq: int) -> Quote:
    now = at("10:00:00") + timedelta(milliseconds=seq)
    return Quote(instrument, Decimal(seq), now, now, Phase.CONTINUOUS, "test", 1, seq=seq)


# A stock number is a new price of that stock, and None is the listener reading.
@given(st.lists(st.one_of(st.none(), st.integers(0, len(STOCKS) - 1)), max_size=60))
def test_a_slow_listener_ends_with_the_last_price_of_each_stock(
    steps: list[int | None],
) -> None:
    async def play() -> None:
        hub = LiveHub()
        listener = hub.subscribe(bars=False)
        await listener.take()  # the empty snapshot
        sent: dict[InstrumentId, Quote] = {}
        got: dict[InstrumentId, Quote] = {}
        read = waiting = 0
        for seq, step in enumerate([*steps, None], 1):
            if step is not None:
                sent[STOCKS[step]] = quote(STOCKS[step], seq)
                hub.publish_quote(sent[STOCKS[step]])
                waiting += 1
            elif waiting:
                _, _, quotes, _ = await listener.take()
                assert len(quotes) == len({q.instrument for q in quotes})
                got |= {q.instrument: q for q in quotes}
                read, waiting = read + len(quotes), 0
        assert got == sent
        assert listener.dropped == sum(s is not None for s in steps) - read

    asyncio.run(play())


def test_a_quote_survives_the_trip_as_json() -> None:
    full = replace(
        quote(INFY, 3),
        price=Decimal("1500.0500"),
        prev_close=Decimal("1490.0000"),
        flags=frozenset({Flag.SYNTHETIC, Flag.SUSPECT}),
        quality=Quality.SUSPECT,
    )
    assert Quote.from_json(full.as_json()) == full
    assert Quote.from_json(quote(INFY, 3).as_json()) == quote(INFY, 3)


async def test_a_provider_that_is_down_for_ten_seconds_comes_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now: list[datetime] = [at("10:00:01")]
    waits: list[float] = []
    real_sleep = asyncio.sleep

    async def sleep(seconds: float) -> None:
        """Only the feed's waits move the clock. The task that saves bars sleeps for good."""
        if seconds == 3600:
            await real_sleep(3600)
        waits.append(seconds)
        now[0] += timedelta(seconds=seconds)
        await real_sleep(0)

    class Down:
        name = "down"
        synthetic = False

        async def stream(self, instruments: Sequence[InstrumentId]) -> AsyncIterator[Tick]:
            if now[0] == at("10:00:01"):
                yield tick("10:00:00", 100)
            elif now[0] >= at("10:00:11"):
                yield tick("10:00:00", 100)  # a snapshot may start with a price we have
                yield tick(f"{now[0]:%H:%M:%S}", 101)
                await real_sleep(3600)
            raise ConnectionRefusedError

    monkeypatch.setattr("harness_market.feed.asyncio.sleep", sleep)
    feed = MarketFeed(Down(), [INFY], clock=lambda: now[0])
    running = asyncio.create_task(feed.run(tick_every=3600))
    async with asyncio.timeout(5):
        while feed.counts["accepted"] < 2:
            await real_sleep(0)
    assert waits == [1, 2, 4, 8]
    assert feed.connected and not running.done()
    assert feed.hub.latest[INFY].price == 101
    assert feed.counts["rejected_duplicate"] == 1
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)
