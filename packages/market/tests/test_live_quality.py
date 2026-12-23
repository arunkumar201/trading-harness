"""Price quality states, feed health events, quote numbering and the live metrics."""

import asyncio
import json
import random
from collections.abc import AsyncIterator, Sequence
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from harness_market import (
    Flag,
    InstrumentId,
    InstrumentMaster,
    InstrumentVersion,
    MarketFeed,
    Quality,
    Tick,
    TickGate,
)
from market_support import DAY, INFY, TCS, at, tick


class Quiet:
    name = "test"

    def __init__(self, *, synthetic: bool = False) -> None:
        self.synthetic = synthetic

    async def stream(self, instruments: Sequence[InstrumentId]) -> AsyncIterator[Tick]:
        await asyncio.sleep(3600)
        yield tick("10:00:00", 1)


def feed_at(clock: list, *, synthetic: bool = False, **options: object) -> MarketFeed:
    return MarketFeed(Quiet(synthetic=synthetic), [INFY, TCS], clock=lambda: clock[0], **options)  # type: ignore[arg-type]


def play(feed: MarketFeed, clock: list, *ticks: Tick) -> None:
    for one in ticks:
        clock[0] = one.received_ts
        feed.on_tick(one)


def every(
    seconds: int, count: int, value: float = 100, instrument: InstrumentId = INFY
) -> list[Tick]:
    start = at("10:00:00")
    return [
        tick(f"{start + timedelta(seconds=seconds * n):%H:%M:%S}", value, instrument=instrument)
        for n in range(count)
    ]


def test_each_quote_is_numbered_and_carries_a_quality() -> None:
    clock = [at("10:00:00")]
    feed = feed_at(clock)
    play(feed, clock, tick("10:00:01", 100), tick("10:00:02", 101))
    quote = feed.hub.latest[INFY]
    assert (quote.seq, quote.quality) == (2, Quality.OK)
    assert quote.as_json()["seq"] == 2 and quote.as_json()["quality"] == "ok"


def test_sample_prices_are_simulated() -> None:
    clock = [at("10:00:00")]
    feed = feed_at(clock, synthetic=True)
    play(feed, clock, replace(tick("10:00:01", 100), synthetic=True))
    assert feed.quality(INFY) is Quality.SIMULATED


def test_the_stale_limit_follows_the_usual_gap_between_ticks() -> None:
    clock = [at("10:00:00")]
    feed = feed_at(clock)
    play(feed, clock, *every(10, 20))  # one tick every ten seconds: a limit of thirty
    last = at("10:03:10")
    assert feed.quality(INFY, last + timedelta(seconds=25)) is Quality.OK
    assert feed.quality(INFY, last + timedelta(seconds=31)) is Quality.STALE
    play(feed, clock, tick("10:04:00", 100))
    assert feed.quality(INFY) is Quality.OK, "a fresh price ends the stale time"


def test_the_stale_limit_stays_between_fifteen_and_sixty_seconds() -> None:
    clock = [at("10:00:00")]
    fast, slow = feed_at(clock), feed_at(clock)
    play(fast, clock, *every(1, 20))
    assert fast.quality(INFY, at("10:00:19") + timedelta(seconds=14)) is Quality.OK
    assert fast.quality(INFY, at("10:00:19") + timedelta(seconds=16)) is Quality.STALE
    play(slow, clock, *every(50, 20))
    last = at("10:15:50")
    assert slow.quality(INFY, last + timedelta(seconds=59)) is Quality.OK
    assert slow.quality(INFY, last + timedelta(seconds=61)) is Quality.STALE


def test_a_stock_with_an_unknown_pace_is_stale_only_after_a_minute() -> None:
    clock = [at("10:00:00")]
    feed = feed_at(clock)
    play(feed, clock, *every(1, 10))  # nine gaps: one short of knowing its pace
    last = at("10:00:09")
    assert feed.quality(INFY, last + timedelta(seconds=59)) is Quality.OK
    assert feed.quality(INFY, last + timedelta(seconds=61)) is Quality.STALE
    play(feed, clock, tick("10:00:10", 100))
    assert feed.quality(INFY, last + timedelta(seconds=17)) is Quality.STALE


def test_a_lone_jump_is_suspect_and_a_confirmed_one_is_not() -> None:
    clock = [at("10:00:00")]
    feed = feed_at(clock)
    steady = [tick(f"10:00:{n:02d}", 100 + 0.05 * (n % 2)) for n in range(1, 21)]
    play(feed, clock, *steady)
    assert feed.quality(INFY) is Quality.OK, "a normal run raises nothing"
    play(feed, clock, tick("10:00:21", 108))
    assert feed.quality(INFY) is Quality.SUSPECT
    assert Flag.SUSPECT in feed.hub.latest[INFY].flags
    play(feed, clock, tick("10:00:22", 100.05))
    assert feed.quality(INFY) is Quality.OK, "back near the old price"
    play(feed, clock, tick("10:00:23", 108), tick("10:00:24", 108.05))
    assert feed.quality(INFY) is Quality.OK, "a second tick near the new price confirms it"


def test_a_price_outside_the_circuit_band_is_suspect() -> None:
    record = InstrumentVersion(
        instrument_uid="infy",
        exchange="NSE",
        symbol="INFY",
        name="Infosys",
        isin="INE009A01021",
        series="EQ",
        sector="IT",
        tick_size=Decimal("0.05"),
        lot_size=1,
        circuit_band_pct=Decimal(5),
        closing_auction=False,
        valid_from=date(2020, 1, 1),
        valid_to=None,
        source="test",
    )
    clock = [at("10:00:00")]
    feed = feed_at(clock, gate=TickGate(instruments=InstrumentMaster([record])))
    feed.gate.prev_close[INFY] = Decimal(100)
    play(feed, clock, tick("10:00:01", 104))
    assert feed.quality(INFY) is Quality.OK
    play(feed, clock, tick("10:00:02", 105.5))
    assert feed.quality(INFY) is Quality.SUSPECT


def test_a_time_ahead_of_ours_is_suspect() -> None:
    clock = [at("10:00:00")]
    feed = feed_at(clock)
    play(feed, clock, tick("10:00:10", 100, delay=-3))
    assert feed.quality(INFY) is Quality.SUSPECT
    assert feed.counts["suspect_future_time"] == 1


def test_a_time_going_backwards_is_counted() -> None:
    clock = [at("10:00:00")]
    feed = feed_at(clock)
    play(feed, clock, tick("10:00:10", 100), tick("10:00:05", 100.05, delay=6))
    assert feed.counts["suspect_backwards"] == 1
    assert feed.hub.latest[INFY].price == Decimal(100), "the newer price stays"


async def test_the_feed_says_when_most_stocks_stop_and_when_they_return() -> None:
    clock = [at("10:00:00")]
    feed = feed_at(clock)
    listener = feed.hub.subscribe()
    await listener.get()
    for second in range(45, 60):  # both are busy stocks: a price every second
        moment = f"09:59:{second}"
        play(feed, clock, tick(moment, 100), tick(moment, 200, instrument=TCS))
    play(feed, clock, tick("10:00:01", 100), tick("10:00:01", 200, instrument=TCS))

    def watch(moment: str) -> list[str]:
        clock[0] = at(moment)
        feed.watch_health()
        return [e.kind for e in feed.events]

    assert watch("10:00:10") == []
    assert watch("10:00:20") == [], "stale, but not for long enough to say so"
    assert watch("10:00:26") == ["feed.stale"]
    play(feed, clock, tick("10:00:30", 100), tick("10:00:30", 200, instrument=TCS))
    assert watch("10:00:31") == ["feed.stale"]
    assert watch("10:00:37") == ["feed.stale", "feed.recovered"]
    frame = await listener.get()
    assert [e["kind"] for e in frame["events"]] == ["feed.stale", "feed.recovered"]
    assert json.loads(json.dumps(frame))["events"][0]["stale"] == 2


async def test_one_thin_stock_going_quiet_is_not_a_stale_feed() -> None:
    clock = [at("10:00:00")]
    feed = feed_at(clock)
    play(feed, clock, tick("10:00:01", 100), tick("10:00:01", 200, instrument=TCS))
    play(feed, clock, tick("10:00:30", 100))
    for moment in ("10:00:31", "10:00:37", "10:00:43"):
        clock[0] = at(moment)
        feed.watch_health()
    assert list(feed.events) == []


async def test_a_slow_reader_still_gets_the_newest_price_of_every_stock() -> None:
    rng = random.Random(7)  # noqa: S311 - repeatable test data
    clock = [at("10:00:00")]
    feed = feed_at(clock)
    listener = feed.hub.subscribe()
    await listener.get()
    last: dict[str, str] = {}
    seen: dict[str, str] = {}
    for n in range(2000):
        who = rng.choice([INFY, TCS])
        value = Decimal(100) + Decimal(rng.randrange(200)) / 100
        play(feed, clock, replace(tick("10:00:01", 1, instrument=who, seq=n), price=value))
        last[who] = str(value)
        if rng.random() < 0.01:
            seen.update({q["instrument"]: q["price"] for q in (await listener.get())["quotes"]})
    seen.update({q["instrument"]: q["price"] for q in (await listener.get())["quotes"]})
    assert seen == last
    health = feed.health()
    assert health["quotes_dropped_total"] == listener.dropped > 1900
    assert 0 <= health["publish_ms"]["p50"] <= health["publish_ms"]["p99"]  # type: ignore[index]
    assert date(2026, 12, 21) == DAY
