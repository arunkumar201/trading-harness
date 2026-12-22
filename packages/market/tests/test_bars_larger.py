"""Larger bars from one-minute bars, the daily bar, corrections and volume from day volume."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from harness_market import BarBuilder, Flag, MarketCalendar, TickGate, TimeBar
from harness_market.bars import daily_bars, resample
from harness_market.quality import Accepted
from market_support import INFY, at, tick


def build(*ticks: object, builder: BarBuilder | None = None) -> tuple[BarBuilder, list]:
    builder, gate, events = builder or BarBuilder(), TickGate(), []
    for one in ticks:
        verdict = gate.check(one)  # type: ignore[arg-type]
        if isinstance(verdict, Accepted):
            events += builder.add(one, verdict)  # type: ignore[arg-type]
    return builder, events


def minute_ticks(count: int) -> list:
    """Three ticks in each of ``count`` minutes from the open."""
    out = []
    for n in range(count):
        for second, move in ((1, 0), (20, 2), (50, 1)):
            moment = at("09:15:00") + timedelta(minutes=n, seconds=second)
            out.append(tick(f"{moment:%H:%M:%S}", 100 + n + move, quantity=10 + n))
    return out


def test_five_minute_bars_equal_the_sum_of_their_minutes() -> None:
    builder, _ = build(*minute_ticks(13))
    builder.flush()
    minutes = builder.current(INFY)
    fives = resample(minutes, 5, MarketCalendar())
    assert [f"{b.start:%H:%M}" for b in fives] == ["09:15", "09:20", "09:25"]
    for five in fives:
        part = [m for m in minutes if five.start <= m.start < five.start + timedelta(minutes=5)]
        assert five.interval == "5m"
        assert (five.open, five.close) == (part[0].open, part[-1].close)
        assert (five.high, five.low) == (max(m.high for m in part), min(m.low for m in part))
        assert five.volume == sum(m.volume for m in part)


def test_hour_bars_start_from_the_session_open() -> None:
    builder, _ = build(tick("09:15:01", 100), tick("10:14:59", 101), tick("10:15:00", 102))
    builder.flush()
    hours = resample(builder.current(INFY), 60, MarketCalendar())
    assert [(f"{b.start:%H:%M}", b.interval) for b in hours] == [("09:15", "1h"), ("10:15", "1h")]


def test_the_daily_bar_comes_from_the_session() -> None:
    builder, _ = build(*minute_ticks(3))
    builder.flush()
    minutes = builder.current(INFY)
    (day,) = daily_bars([replace(minutes[0], flags=frozenset({Flag.GAP})), *minutes[1:]])
    assert (day.interval, day.start) == ("1d", at("09:15:00"))
    assert (day.open, day.close) == (Decimal(100), Decimal(103))
    assert day.volume == sum(m.volume for m in minutes)
    assert Flag.GAP in day.flags


def test_a_correction_shows_what_the_bar_was() -> None:
    _, events = build(tick("10:00:10", 100), tick("10:01:10", 101), tick("10:00:30", 120))
    (fix,) = [e for e in events if e.kind == "correction"]
    assert fix.previous is not None
    assert (fix.previous.high, fix.bar.high) == (Decimal(100), Decimal(120))
    assert (fix.previous.revision, fix.bar.revision) == (0, 1)


def test_repeated_ticks_change_nothing() -> None:
    ticks = minute_ticks(4)
    once, _ = build(*ticks)
    twice, _ = build(*[t for one in ticks for t in (one, one)])
    assert once.current(INFY) == twice.current(INFY)


def test_volume_is_the_rise_of_the_day_volume() -> None:
    ticks = [
        replace(tick("10:00:01", 100, quantity=5), day_volume=1000),
        replace(tick("10:00:02", 100, quantity=5), day_volume=1070),  # 70 traded, not 5
        replace(tick("10:00:03", 100, quantity=5), day_volume=1100),
    ]
    builder, _ = build(*ticks)
    (bar,) = builder.current(INFY)
    assert bar.volume == 5 + 70 + 30
    assert Flag.FEED_RESET not in bar.flags


def test_a_falling_day_volume_is_a_feed_reset() -> None:
    builder, _ = build(
        replace(tick("10:00:01", 100, quantity=5), day_volume=1000),
        replace(tick("10:00:02", 100, quantity=8), day_volume=200),
    )
    (bar,) = builder.current(INFY)
    assert bar.volume == 13 and Flag.FEED_RESET in bar.flags
    assert isinstance(bar, TimeBar) and bar.start.date() == date(2026, 12, 21)
