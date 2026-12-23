"""The five faults the reviewer found on this branch, one test or two each."""

import asyncio
from collections.abc import AsyncIterator, Sequence
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest
from harness.tools import Health
from harness_market import (
    BarStore,
    Flag,
    InstrumentId,
    LiveMarketConnector,
    MarketFeed,
    Tick,
    TimeBar,
    backfill,
)
from harness_market.providers import ReplaySource, VibeSource, practice_clock
from harness_market.session import IST, OPEN
from market_support import DAY, INFY, at, tick

FRIDAY = date(2026, 12, 18)


class Open:
    """An open connection that sends its ticks and then nothing."""

    name = "test"
    synthetic = False

    def __init__(self, *ticks: Tick) -> None:
        self.ticks = ticks

    async def stream(self, instruments: Sequence[InstrumentId]) -> AsyncIterator[Tick]:
        for t in self.ticks:
            yield t
        await asyncio.sleep(3600)


async def test_a_silent_open_feed_is_noticed() -> None:
    now = [at("09:00:00")]
    feed = MarketFeed(Open(tick("10:00:10", 100)), [INFY], clock=lambda: now[0])
    connector = LiveMarketConnector(feed)
    task = asyncio.create_task(feed.run(tick_every=0.01))
    await asyncio.sleep(0.05)
    now[0] = at("10:00:12")
    assert (await connector.status())[0] is Health.OK
    now[0] = at("10:01:10")
    await asyncio.sleep(0.05)
    health, detail = await connector.status()
    assert health is Health.DEGRADED and "No price" in detail
    (bar,) = feed.builder.current(INFY)
    assert Flag.GAP in bar.flags, "the minute closed during the silence must say so"
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_a_short_pause_does_not_close_a_bar_early() -> None:
    now = [at("09:00:00")]
    feed = MarketFeed(Open(tick("10:00:50", 100)), [INFY], clock=lambda: now[0])
    task = asyncio.create_task(feed.run(tick_every=0.01))
    await asyncio.sleep(0.05)
    now[0] = at("10:01:10")  # past the bar's end, but not yet known whether the feed is alive
    await asyncio.sleep(0.05)
    assert feed.counts["bars_closed"] == 0
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


class Drops:
    """Loses the connection, then on coming back sends an old tick before new ones."""

    name = "test"
    synthetic = False

    def __init__(self) -> None:
        self.calls = 0
        self.done = asyncio.Event()

    async def stream(self, instruments: Sequence[InstrumentId]) -> AsyncIterator[Tick]:
        self.calls += 1
        if self.calls == 1:
            yield tick("10:00:10", 100)
            raise ConnectionResetError
        # Stamped before the outage, received just after the connection came back.
        yield tick("10:00:15", 101, delay=167)
        yield tick("10:03:05", 102)
        self.done.set()
        await asyncio.sleep(3600)


async def test_an_old_tick_does_not_clear_the_gap() -> None:
    source = Drops()
    now = [at("10:00:20")]
    feed = MarketFeed(source, [INFY], clock=lambda: now[0])
    task = asyncio.create_task(feed.run(tick_every=60))
    async with asyncio.timeout(5):
        await source.done.wait()
    flags = {b.start: b.flags for b in feed.builder.current(INFY)}
    assert Flag.GAP in flags[at("10:00:00")]
    assert Flag.GAP in flags[at("10:03:00")]
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


class Adjusted:
    name = "adjusted"
    synthetic = False
    adjusted = True

    def __init__(self, level: int, *days: date) -> None:
        self.level, self.days = Decimal(level), days

    def daily(self, instruments: Sequence[InstrumentId], start: date, end: date) -> list[TimeBar]:
        value = self.level
        return [
            TimeBar(INFY, "1d", datetime.combine(d, OPEN, IST), value, value, value, value, 1, "a")
            for d in self.days
            if start <= d <= end
        ]


def test_appending_after_a_split_is_refused_without_an_overlap(tmp_path: Path) -> None:
    store = BarStore(tmp_path, synthetic=False, adjusted=True)
    backfill(Adjusted(1000, date(2026, 12, 17), FRIDAY), store, [INFY], date(2026, 12, 17), FRIDAY)
    after_split = Adjusted(500, FRIDAY, DAY)
    with pytest.raises(ValueError, match="overlap"):
        backfill(after_split, store, [INFY], DAY, DAY)
    with pytest.raises(ValueError, match="restated"):
        backfill(after_split, store, [INFY], FRIDAY, DAY)
    assert [b.close for b in store.read("1d")] == [1000, 1000]
    assert backfill(Adjusted(1000, FRIDAY, DAY), store, [INFY], FRIDAY, DAY) == 1


class Junk:
    name = "junk"

    def fetch(
        self, codes: list[str], start_date: str, end_date: str, *, interval: str = "1D"
    ) -> dict[str, pd.DataFrame]:
        days = ["2026-12-18", "2026-12-20", "2026-12-21", "2026-12-22", "2026-12-25"]
        row = {"open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "volume": 1.0}
        return {codes[0]: pd.DataFrame([row] * len(days), index=pd.to_datetime(days))}


def test_unfinished_holiday_and_sunday_rows_are_not_daily_bars(tmp_path: Path) -> None:
    source = VibeSource(Junk(), adjusted=True, clock=lambda: at("11:00:00", date(2026, 12, 22)))
    store = BarStore(tmp_path, synthetic=False, adjusted=True)
    backfill(source, store, [INFY], date(2026, 12, 1), date(2026, 12, 31))
    assert [b.start.astimezone(IST).date() for b in store.read("1d")] == [FRIDAY, DAY]


async def test_status_says_when_every_price_is_refused() -> None:
    feed = MarketFeed(ReplaySource([]), [INFY], clock=lambda: at("10:00:00"))
    feed.connected = True
    for second in range(30):
        feed.on_tick(tick(f"10:00:{second:02d}", 0))
    health, detail = await LiveMarketConnector(feed).status()
    assert health is Health.DEGRADED and "bad_price" in detail


async def test_a_year_without_a_holiday_list_is_reported_not_hidden() -> None:
    feed = MarketFeed(ReplaySource([]), [INFY], clock=lambda: at("10:00:00", date(2028, 1, 3)))
    feed.connected = True
    health, detail = await LiveMarketConnector(feed).status()
    assert health is Health.DEGRADED and "2028" in detail


def test_sample_prices_still_move_in_a_year_without_a_list() -> None:
    clock = practice_clock(lambda: at("10:00:00", date(2028, 1, 3)))
    assert clock() == at("10:00:00", date(2027, 12, 31))


def test_a_stock_frozen_since_the_morning_is_stale_after_the_close() -> None:
    now = [at("18:00:00")]
    feed = MarketFeed(ReplaySource([]), [INFY], clock=lambda: now[0])
    feed.on_tick(tick("10:00:00", 100))
    feed.last_received = at("15:30:00")  # other stocks kept the feed busy
    assert feed.is_stale(INFY)


async def test_the_pause_between_pre_open_and_open_is_not_silence() -> None:
    now = [at("09:08:00")]
    feed = MarketFeed(Open(tick("09:08:00", 100)), [INFY], clock=lambda: now[0])
    task = asyncio.create_task(feed.run(tick_every=0.01))
    await asyncio.sleep(0.05)
    now[0] = at("09:15:05")  # nothing trades between the pre-open auction and the open
    await asyncio.sleep(0.05)
    assert not feed.silent()
    now[0] = at("09:15:45")
    assert feed.silent(), "but a feed that stays quiet after the open is silent"
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


def test_filling_a_hole_without_a_shared_day_is_refused(tmp_path: Path) -> None:
    store = BarStore(tmp_path, synthetic=False, adjusted=True)
    monday, tuesday, wednesday = date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 16)
    backfill(Adjusted(1000, monday, wednesday), store, [INFY], monday, wednesday)
    with pytest.raises(ValueError, match="overlap"):
        backfill(Adjusted(500, tuesday), store, [INFY], tuesday, tuesday)
