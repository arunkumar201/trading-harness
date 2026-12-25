from __future__ import annotations

from datetime import timedelta

import pytest
from analysis_support import LIVE_DAY, NAME, bars, engine, quote, rising
from harness.tools import ToolError
from harness_analysis import LiveAnalysisEngine, Quality
from harness_analysis.engine import SESSION_MINUTES


def test_before_any_quote_it_shows_the_last_finished_day() -> None:
    made, _ = engine()
    view = made.view(NAME)
    assert view.status == "closed"
    assert view.price == 139.5
    assert view.session == LIVE_DAY - timedelta(days=3)
    assert view.volume.basis == "full_day" and view.volume.ratio == 1.0
    assert view.intraday.vwap is None
    assert view.technicals is not None


def test_quotes_move_the_figures() -> None:
    made, _ = engine()
    before = made.view(NAME).technicals
    assert made.on_quote(quote("09:15:05", 141.0, volume=100, seq=1))
    assert made.on_quote(quote("09:15:30", 143.0, volume=400, seq=2))
    view = made.view(NAME)
    assert (view.status, view.price, view.open, view.high, view.low) == (
        "live",
        143.0,
        141.0,
        143.0,
        141.0,
    )
    assert view.volume_traded == 400
    assert view.intraday.vwap == pytest.approx((141 * 100 + 143 * 300) / 400)
    assert view.change_pct == pytest.approx((143 / 139.5 - 1) * 100, abs=0.01)
    assert before is not None and view.technicals is not None
    assert view.technicals.ma5 > before.ma5


@pytest.mark.parametrize(
    "bad",
    [
        quote("09:00:00", 140.0),  # before the open
        quote("16:00:00", 140.0),  # long after the close
        quote("10:00:00", -1.0),
        quote("10:00:00", float("nan")),
        quote("10:00:00", 140.0, quality=Quality.SUSPECT),
        quote("10:00:00", 140.0, quality=Quality.STALE),
        quote("10:00:00", 140.0, name="NSE:OTHER"),
        quote("10:00:00", 140.0, on=LIVE_DAY - timedelta(days=3)),  # that day is finished
    ],
)
def test_doubtful_quotes_change_nothing(bad: object) -> None:
    made, _ = engine()
    before = made.view(NAME)
    assert not made.on_quote(bad)  # type: ignore[arg-type]
    assert made.view(NAME) == before
    assert made.rejected == 1


def test_late_and_repeated_quotes_are_dropped() -> None:
    made, _ = engine()
    assert made.on_quote(quote("10:00:00", 141.0, seq=5))
    assert not made.on_quote(quote("10:00:00", 150.0, seq=5))
    assert not made.on_quote(quote("09:59:00", 150.0, seq=9))
    assert made.view(NAME).price == 141.0


def test_volume_is_compared_with_the_same_time_of_day() -> None:
    profile = [1000.0 * (i + 1) for i in range(SESSION_MINUTES)]
    made, _ = engine(profile=profile)
    made.on_quote(quote("09:15:01", 140.0, volume=10, seq=1))
    assert made.view(NAME).volume.basis == "unavailable"  # too early to judge
    made.on_quote(quote("09:25:00", 140.0, volume=20_000, seq=2))
    volume = made.view(NAME).volume
    assert (volume.basis, volume.ratio, volume.state) == ("same_time_of_day", 2.0, "heavy_up")


def test_a_late_start_does_not_guess_volume_or_an_opening_range() -> None:
    profile = [1000.0 * (i + 1) for i in range(SESSION_MINUTES)]
    made, _ = engine(profile=profile)
    made.on_quote(quote("11:00:00", 140.0, volume=50, seq=1))
    view = made.view(NAME)
    assert view.volume.ratio is None and view.volume.state is None
    assert view.intraday.opening_high is None
    assert any("only from 11:00" in note for note in view.notes)


def test_a_new_day_adds_yesterday_to_the_history() -> None:
    made, _ = engine()
    made.on_quote(quote("09:15:00", 150.0, volume=10, seq=1))
    made.on_quote(quote("15:30:00", 151.0, volume=900, seq=2))
    assert made.view(NAME).status == "closed"
    tomorrow = LIVE_DAY + timedelta(days=1)
    made.on_quote(quote("09:15:00", 152.0, volume=5, seq=3, on=tomorrow))
    view = made.view(NAME)
    assert view.session == tomorrow and view.volume_traded == 5
    assert view.change_pct == pytest.approx((152 / 151 - 1) * 100, abs=0.01)


@pytest.mark.parametrize("only", ["12:00:00", "09:15:00"])  # late start, feed stopped early
def test_after_a_short_day_volume_is_not_judged(only: str) -> None:
    made, _ = engine()
    made.on_quote(quote(only, 140.0, volume=5, seq=1))
    tomorrow = LIVE_DAY + timedelta(days=1)
    made.on_quote(quote("09:15:00", 140.0, volume=5, seq=2, on=tomorrow))
    made.on_quote(quote("15:30:00", 140.0, volume=900, seq=3, on=tomorrow))
    assert made.view(NAME).volume.ratio is None


def test_price_goes_stale_when_nothing_arrives() -> None:
    made, clock = engine()
    made.on_quote(quote("10:00:00", 141.0))
    clock.now = 14
    assert made.view(NAME).status == "live"
    clock.now = 16
    assert made.view(NAME).status == "stale"


def test_a_price_said_again_as_stale_ends_live_at_once() -> None:
    made, _ = engine()
    made.on_quote(quote("10:00:00", 141.0))
    again = quote("10:00:00", 141.0, seq=2, quality=Quality.STALE)
    assert made.on_quote(again), "listeners have to hear of it"
    assert (made.view(NAME).status, made.view(NAME).price) == ("stale", 141.0)
    assert made.on_quote(quote("10:00:01", 142.0, seq=3))
    assert made.view(NAME).status == "live" and made.rejected == 0


def test_quiet_after_the_last_minute_is_the_close() -> None:
    made, clock = engine()
    made.on_quote(quote("15:29:30", 141.0))
    clock.now = 60
    assert made.view(NAME).status == "closed"


def test_old_history_is_pointed_out() -> None:
    made, _ = engine()
    made.on_quote(quote("09:15:00", 141.0, on=LIVE_DAY + timedelta(days=14)))
    assert any(note.startswith("History ends on") for note in made.view(NAME).notes)


def test_events_are_raised_once_when_a_minute_ends() -> None:
    made, _ = engine([100.0] * 80)
    made.on_quote(quote("09:15:00", 100.2, seq=1))
    made.on_quote(quote("09:16:00", 100.2, seq=2))  # sets the starting point
    assert made.events() == []
    made.on_quote(quote("09:16:30", 90.0, seq=3))
    assert made.events() == []  # the minute is not over
    made.on_quote(quote("09:17:00", 90.0, seq=4))
    kinds = [event.kind for event in made.events()]
    assert "lost_ma20" in kinds and "signal_changed" in kinds
    made.on_quote(quote("09:18:00", 90.0, seq=5))
    assert [event.kind for event in made.events()] == kinds
    made.on_quote(quote("09:19:00", 120.0, seq=6))
    made.on_quote(quote("09:20:00", 120.0, seq=7))
    made.on_quote(quote("09:21:00", 90.0, seq=8))
    made.on_quote(quote("09:22:00", 120.0, seq=9))
    made.on_quote(quote("09:23:00", 120.0, seq=10))
    later = [event.kind for event in made.events()]
    assert later.count("breakout") == 1  # once a session
    assert "regained_ma20" in later
    assert [event.seq for event in made.events()] == sorted(e.seq for e in made.events())


def test_five_minute_averages_and_opening_range() -> None:
    made, _ = engine()
    for minute in range(0, 120):
        clock = f"{9 + (15 + minute) // 60:02d}:{(15 + minute) % 60:02d}:00"
        made.on_quote(quote(clock, 140.0 + minute * 0.1, volume=minute + 1, seq=minute + 1))
    intraday = made.view(NAME).intraday
    assert intraday.opening_high == pytest.approx(141.4)
    assert intraday.opening_low == 140.0
    assert intraday.ema9_5m is not None and intraday.ema21_5m is not None
    assert intraday.ema9_5m > intraday.ema21_5m


def test_patterns_come_from_finished_days() -> None:
    made = LiveAnalysisEngine()
    history = bars(rising(start=200.0, step=-1.0))
    down, up = history[-3], history[-2]
    history[-3] = down.model_copy(
        update={"open": 126.0, "high": 126.5, "low": 120.5, "close": 121.0}
    )
    history[-2] = up.model_copy(update={"open": 120.0, "high": 128.5, "low": 119.5, "close": 128.0})
    made.load(NAME, history)
    assert "Bullish Engulfing" in [p.name for p in made.view(NAME).patterns]


def test_unknown_instrument_and_empty_history() -> None:
    made = LiveAnalysisEngine()
    with pytest.raises(ToolError):
        made.view(NAME)
    with pytest.raises(ValueError):
        made.load(NAME, [])
    made.load(NAME, bars([100.0] * 5))
    view = made.view(NAME)
    assert view.technicals is None and view.notes


def test_patterns_of_a_new_day_are_found_apart_from_the_scan() -> None:
    made, _ = engine()
    before = made.view(NAME).patterns
    made.on_quote(quote("09:15", 141, volume=10, seq=1))
    assert made.view(NAME, patterns=False).patterns == []
    made.fill_patterns()
    found = made.view(NAME, patterns=False).patterns
    assert found == made.view(NAME).patterns
    assert isinstance(before, list)


def test_switched_off_it_follows_prices_and_tells_nothing_afterwards() -> None:
    made, _ = engine()
    made.on_quote(quote("09:15", 141, volume=10, seq=1))
    made.watch(False)
    for n, price in enumerate((100, 90, 200), start=2):
        made.on_quote(quote(f"09:{14 + n}", price, volume=10 * n, seq=n))
    assert made.view(NAME).price == 200 and made.events() == []
    made.watch(True)
    made.on_quote(quote("09:20", 90, volume=60, seq=9))
    assert {e.kind for e in made.events()} <= {"breakout"}  # no change of a reading is made up
