"""Faults a second agent found in the new live, history and adjustment code."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from harness_market import (
    ActionType,
    BarBuilder,
    BarStore,
    CorporateAction,
    Flag,
    InstrumentMaster,
    InstrumentVersion,
    Quality,
    TickGate,
    TimeBar,
    adjust,
)
from harness_market.bars import daily_bars
from harness_market.providers.replay import load, record
from harness_market.quality import Accepted
from market_support import DAY, INFY, TCS, at, tick
from test_live_quality import every, feed_at, play

NEXT = date(2026, 12, 22)


def bars(*ticks: object) -> list[TimeBar]:
    builder, gate = BarBuilder(), TickGate()
    for one in ticks:
        verdict = gate.check(one)  # type: ignore[arg-type]
        if isinstance(verdict, Accepted):
            builder.add(one, verdict)  # type: ignore[arg-type]
    builder.flush()
    return builder.current(INFY)


def dv(clock: str, quantity: int, day_volume: int, value: float = 100) -> object:
    return replace(tick(clock, value, quantity, delay=30), day_volume=day_volume)


@pytest.mark.parametrize(
    "ticks",
    [
        [dv("10:00:01", 100, 100), dv("10:00:03", 20, 130), dv("10:00:02", 10, 110)],
        [dv("10:00:01", 100, 100), dv("10:00:03", 20, 130), dv("10:00:03", 10, 110, 101)],
    ],
)
def test_a_reordered_tick_adds_no_volume_twice(ticks: list) -> None:
    (bar,) = bars(*ticks)
    assert bar.volume == 130 and Flag.FEED_RESET not in bar.flags


def test_the_first_bar_of_the_day_holds_all_volume_so_far() -> None:
    (bar,) = bars(dv("09:15:02", 10, 50_000), dv("09:15:40", 100, 50_100))
    assert bar.volume == 50_100


def test_bursts_of_prints_do_not_shrink_the_stale_limit() -> None:
    clock = [at("10:00:00")]
    feed = feed_at(clock)
    ticks = [
        tick(f"10:{n // 4:02d}:{(n % 4) * 15:02d}", 100, seq=n * 3 + k)
        for n in range(16)
        for k in range(3)
    ]
    play(feed, clock, *ticks)
    last = at("10:03:45")
    assert feed.quality(INFY, last + timedelta(seconds=20)) is Quality.OK


def test_the_open_is_not_stale_because_of_the_pre_open_price() -> None:
    clock = [at("09:00:00")]
    feed = feed_at(clock)
    play(feed, clock, tick("09:07:00", 100))
    assert feed.quality(INFY, at("09:15:05")) is Quality.OK
    assert feed.quality(INFY, at("09:15:59")) is Quality.OK
    assert feed.quality(INFY, at("09:16:01")) is Quality.STALE
    assert feed.quality(INFY, at("09:15:05", NEXT)) is Quality.STALE, "yesterday's price is old"


def test_a_stock_that_trades_every_ninety_seconds_is_not_a_stale_feed() -> None:
    clock = [at("10:00:00")]
    feed = feed_at(clock)
    play(feed, clock, *every(90, 15))
    for seconds in range(1, 90, 5):
        clock[0] = at("10:21:00") + timedelta(seconds=seconds)
        feed.watch_health()
    assert list(feed.events) == []


async def test_a_dead_feed_is_not_recovered_by_a_new_morning() -> None:
    clock = [at("15:00:00")]
    feed = feed_at(clock)
    play(feed, clock, tick("15:00:01", 100), tick("15:00:01", 200, instrument=TCS))
    for moment in (at("15:10:00"), at("15:10:06"), at("09:15:07", NEXT), at("09:15:20", NEXT)):
        clock[0] = moment
        feed.watch_health()
    assert [e.kind for e in feed.events] == ["feed.stale"]
    assert "Most stocks" not in (feed.problem() or "")


def test_the_daily_file_replaces_a_daily_bar_built_from_minutes(tmp_path: Path) -> None:
    corrected = bars(tick("10:00:10", 100), tick("10:01:10", 101), tick("10:00:30", 120))
    (built,) = daily_bars(corrected)
    official = replace(built, close=Decimal("100.75"), volume=999, revision=0, flags=frozenset())
    store = BarStore(tmp_path, synthetic=False)
    store.write([built])
    store.write([official])
    store.write([built])
    assert [(b.close, b.volume) for b in store.read("1d")] == [(Decimal("100.75"), 999)]


def test_a_late_tick_far_from_the_price_is_suspect() -> None:
    clock = [at("10:00:00")]
    feed = feed_at(clock)
    play(feed, clock, *[tick(f"10:00:{n:02d}", 100) for n in range(1, 31)])
    play(feed, clock, tick("10:00:15", 50, delay=20))
    (bar,) = feed.builder.current(INFY)
    assert Flag.SUSPECT in bar.flags


def test_pre_open_swings_do_not_hide_a_bad_print() -> None:
    clock = [at("09:00:00")]
    feed = feed_at(clock)
    play(feed, clock, *[tick(f"09:00:{n:02d}", 100 + 4 * (n % 2)) for n in range(1, 21)])
    play(feed, clock, *[tick(f"09:15:{n:02d}", 100) for n in range(1, 4)])
    play(feed, clock, tick("09:15:10", 130))
    play(feed, clock, *[tick(f"09:16:{n:02d}", 100) for n in range(1, 15)])
    play(feed, clock, tick("09:16:20", 112))
    assert feed.quality(INFY) is Quality.SUSPECT


def test_a_replayed_day_keeps_the_day_volume(tmp_path: Path) -> None:
    ticks = [dv("10:00:01", 10, 500), dv("10:00:02", 10, 900)]
    record(tmp_path / "day.jsonl", ticks)  # type: ignore[arg-type]
    assert load(tmp_path / "day.jsonl") == ticks


def test_an_unfinished_bar_is_not_adjusted() -> None:
    money = Decimal(100)
    start = at("09:15:00")
    today = TimeBar(INFY, "1d", start, money, money, money, money, 1, "t")
    with pytest.raises(ValueError, match="not finished"):
        adjust([today], [], at("10:00:00"), include_dividends=False)
    with pytest.raises(ValueError, match="not finished"):
        adjust([replace(today, interval="5m")], [], at("09:17:00"), include_dividends=False)
    assert adjust([today], [], at("15:35:00"), include_dividends=False).bars == (today,)


def test_a_split_does_not_make_every_price_suspect() -> None:
    record_ = InstrumentVersion(
        instrument_uid="infy",
        exchange="NSE",
        symbol="INFY",
        name="Infosys",
        isin="INE009A01021",
        series="EQ",
        sector="IT",
        tick_size=Decimal("0.05"),
        lot_size=1,
        circuit_band_pct=Decimal(10),
        closing_auction=False,
        valid_from=date(2020, 1, 1),
        valid_to=None,
        source="test",
    )
    split = CorporateAction(
        instrument=INFY,
        type=ActionType.SPLIT,
        ex_date=DAY,
        record_date=DAY,
        ratio=(5, 1),
        amount=None,
        announced_at=at("10:00:00", date(2026, 12, 1)),
        available_at=at("10:00:00", date(2026, 12, 1)),
        source="test",
    )
    clock = [at("09:00:00")]
    feed = feed_at(clock, gate=TickGate(instruments=InstrumentMaster([record_])))
    money = Decimal(1000)
    friday = TimeBar(
        INFY, "1d", at("09:15:00", date(2026, 12, 18)), money, money, money, money, 1, "t"
    )
    feed.load_previous_closes([friday], actions=[split])
    play(feed, clock, tick("10:00:01", 200))
    assert feed.quality(INFY) is Quality.OK
    assert feed.hub.latest[INFY].prev_close == Decimal(200)


async def test_the_closing_auction_is_not_silence() -> None:
    clock = [at("15:14:00")]
    feed = feed_at(clock, gate=TickGate(closing_auction=[INFY, TCS]))
    play(feed, clock, tick("15:14:59", 100))
    feed.connected = True
    assert not feed.silent(at("15:16:00"))
