"""Restarts, outages and bad input. Each of these once lost or damaged saved prices."""

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from harness_market import BarStore, Flag, InstrumentId, MarketFeed, Tick, TimeBar, backfill, serve
from harness_market.providers import ReplaySource
from harness_market.quality import Rejected, TickGate
from harness_market.session import IST, OPEN
from market_support import DAY, INFY, TCS, at, tick

FRIDAY = date(2026, 12, 18)


class Live:
    """Yields its ticks, then stays quiet as an open connection does."""

    name = "test"
    synthetic = False

    def __init__(self, *ticks: Tick) -> None:
        self.ticks = ticks
        self.done = asyncio.Event()

    async def stream(self, instruments: Sequence[InstrumentId]) -> AsyncIterator[Tick]:
        for t in self.ticks:
            yield t
        self.done.set()
        await asyncio.sleep(3600)


async def live_run(store: BarStore, started: str, closes_at: str, *ticks: Tick) -> MarketFeed:
    now = [at(started)]
    source = Live(*ticks)
    feed = MarketFeed(source, [INFY], store=store, clock=lambda: now[0])
    task = asyncio.create_task(feed.run(tick_every=3600))
    await source.done.wait()
    now[0] = at(closes_at)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    return feed


def saved(store: BarStore) -> dict[datetime, tuple[int, int, frozenset[Flag]]]:
    return {b.start: (int(b.close), b.volume, b.flags) for b in store.read("1m", [INFY])}


async def test_a_last_trade_sent_on_connecting_cannot_damage_saved_bars(tmp_path: Path) -> None:
    store = BarStore(tmp_path, synthetic=False)
    await live_run(
        store, "09:00:00", "10:05:00", tick("10:00:01", 100, 500), tick("10:00:50", 110, 500)
    )
    feed = await live_run(
        store, "10:30:30", "10:35:00", tick("10:00:59", 1, 1), tick("10:30:40", 120, 5)
    )
    assert saved(store)[at("10:00:00")] == (110, 1000, frozenset())
    assert saved(store)[at("10:30:00")][2] == {Flag.GAP}
    assert feed.builder.too_late == 1


async def test_yesterdays_tick_after_midnight_is_ignored(tmp_path: Path) -> None:
    store = BarStore(tmp_path, synthetic=False)
    feed = MarketFeed(ReplaySource([]), [INFY], store=store)
    feed.on_tick(tick("15:29:00", 105, 1800, day=FRIDAY))
    feed._emit(feed.builder.advance(at("15:31:00", FRIDAY)))
    feed._emit(feed.builder.advance(at("00:00:01")))
    feed.on_tick(tick("15:29:59", 1, 1, day=FRIDAY))
    feed._emit(feed.builder.flush())
    await feed.write_pending()
    assert [(b.close, b.volume, b.revision) for b in store.read("1m")] == [(105, 1800, 0)]


async def test_a_disconnect_at_the_close_does_not_lose_the_last_minute(tmp_path: Path) -> None:
    store = BarStore(tmp_path, synthetic=False)

    class Ends(Live):
        async def stream(self, instruments: Sequence[InstrumentId]) -> AsyncIterator[Tick]:
            yield tick("15:29:30", 100)
            raise ConnectionResetError

    now = [at("15:28:00")]
    feed = MarketFeed(Ends(), [INFY], store=store, clock=lambda: now[0])
    task = asyncio.create_task(feed.run(tick_every=0.01))
    await asyncio.sleep(0.05)
    assert feed.counts["accepted"] >= 1
    now[0] = at("15:45:00")
    await asyncio.sleep(0.2)
    assert store.read("1m"), "the bar was still unsaved while the feed was down"
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert saved(store)[at("15:29:00")][0] == 100


async def test_one_unstorable_bar_does_not_stop_recording(tmp_path: Path) -> None:
    gate = TickGate()
    for bad in ("100.12345", "1e15", "NaN"):
        broken = tick("10:00:00", 1)
        object.__setattr__(broken, "price", Decimal(bad))
        assert gate.check(broken) is Rejected.BAD_PRICE

    store = BarStore(tmp_path, synthetic=False)
    feed = MarketFeed(ReplaySource([]), [INFY], store=store)
    huge, fine = Decimal("1e15"), Decimal(5)
    for value, who in ((huge, INFY), (fine, TCS)):
        feed._unwritten.append(
            TimeBar(who, "1m", at("10:00:00"), value, value, value, value, 1, "test")
        )
    await feed.write_pending()
    assert [b.instrument for b in store.read("1m")] == [TCS]
    assert feed.counts["bars_lost"] == 1 and feed.recording


class Adjusted:
    name = "adjusted"
    synthetic = False
    adjusted = True

    def __init__(self, level: int) -> None:
        self.level = Decimal(level)

    def daily(self, instruments: Sequence[InstrumentId], start: date, end: date) -> list[TimeBar]:
        value = self.level
        return [
            TimeBar(INFY, "1d", datetime.combine(d, OPEN, IST), value, value, value, value, 1, "a")
            for d in (FRIDAY, DAY)
            if start <= d <= end
        ]


def test_restated_adjusted_history_must_be_replaced_whole(tmp_path: Path) -> None:
    store = BarStore(tmp_path, synthetic=False, adjusted=True)
    backfill(Adjusted(1000), store, [INFY], FRIDAY, DAY)
    with pytest.raises(ValueError, match="restated"):
        backfill(Adjusted(900), store, [INFY], DAY, DAY)
    assert [b.close for b in store.read("1d")] == [1000, 1000]
    assert backfill(Adjusted(900), store, [INFY], FRIDAY, DAY) == 2


def test_previous_close_is_dropped_when_the_day_changes() -> None:
    feed = MarketFeed(ReplaySource([]), [INFY], clock=lambda: at("09:00:00", FRIDAY))
    close = Decimal(100)
    thursday = datetime.combine(date(2026, 12, 17), OPEN, IST)
    feed.load_previous_closes(
        [TimeBar(INFY, "1d", thursday, close, close, close, close, 1, "test")]
    )
    feed.on_tick(tick("10:00:00", 150, day=FRIDAY))
    assert Flag.PRICE_JUMP in feed.hub.latest[INFY].flags
    feed.on_tick(tick("10:00:00", 151))
    assert feed.hub.latest[INFY].prev_close is None
    assert Flag.PRICE_JUMP not in feed.hub.latest[INFY].flags


def test_a_feed_that_died_in_the_morning_stays_stale_overnight() -> None:
    now = [at("15:31:00")]
    feed = MarketFeed(ReplaySource([]), [INFY], clock=lambda: now[0])
    feed.on_tick(tick("10:00:00", 100))
    assert feed.is_stale(INFY)
    now[0] = at("09:10:00") + timedelta(days=1)
    assert feed.is_stale(INFY)


async def test_serve_groups_updates_into_few_frames() -> None:
    feed = MarketFeed(ReplaySource([]), [INFY])
    sub = feed.hub.subscribe()
    sent: list[str] = []

    async def send(text: str) -> None:
        sent.append(text)

    task = asyncio.create_task(serve(sub, send, min_interval=0.05))
    for second in range(30):
        feed.on_tick(tick(f"10:00:{second:02d}", 100 + second))
        await asyncio.sleep(0.002)
    await asyncio.sleep(0.1)
    sub.close()
    await task
    assert len(sent) < 10
    assert json.loads(sent[-1])["quotes"][0]["price"] == "129.0000"


def test_reading_survives_a_merge_by_another_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, other = BarStore(tmp_path, synthetic=False), BarStore(tmp_path, synthetic=False)
    one = Decimal(1)
    for minute in ("10:00:00", "10:01:00"):
        store.write([TimeBar(INFY, "1m", at(minute), one, one, one, one, 1, "test")])
    listed = store._files

    def merge_after_listing(interval: str) -> list[Path]:
        monkeypatch.setattr(store, "_files", listed)
        files = listed(interval)
        other.compact("1m", DAY)
        return files

    monkeypatch.setattr(store, "_files", merge_after_listing)
    assert len(store.read("1m")) == 2
