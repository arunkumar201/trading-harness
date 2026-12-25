from __future__ import annotations

import sqlite3
import statistics
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from alert_support import DAY, STOCK, Desk, event
from conftest import HOLIDAY, ist
from harness_monitoring.alerts.bars import Bar
from harness_monitoring.alerts.rules import AlertSpec, Interval
from harness_monitoring.calendar import SessionCalendar
from harness_monitoring.clock import ManualClock

ABOVE_100 = {"kind": "price_level", "side": "above", "level": "100"}
BELOW_100 = {"kind": "price_level", "side": "below", "level": "100"}


@pytest.fixture
def desk(db_path: Path, calendar: SessionCalendar, clock: ManualClock) -> Desk:
    return Desk(db_path, calendar, clock)


# --- once per occurrence


def test_a_one_time_level_fires_once_and_is_done(desk: Desk) -> None:
    rule_id = desk.add(ABOVE_100)
    assert desk.fired([99, 100, 101, 98, 102]) == [1]
    assert desk.store.require(rule_id).status == "done"
    assert desk.saved()[0].title == "RELIANCE is at ₹100.00, at or above ₹100.00"


def test_a_repeating_level_needs_a_clear_move_back(desk: Desk) -> None:
    desk.add(ABOVE_100, repeat="every")
    # 99.95 is inside the 0.1 percent band, so the price only wobbles around the level.
    assert desk.fired([99, 101, 99.95, 101, 99.9, 101]) == [1, 5]


def test_below_mirrors_above(desk: Desk) -> None:
    desk.add(BELOW_100, repeat="every")
    assert desk.fired([101, 100, 100.05, 99, 100.1, 99]) == [1, 5]


def test_cooldown_delays_the_next_alert(desk: Desk) -> None:
    desk.add(ABOVE_100, repeat="every", cooldown_seconds=60)
    assert desk.fired([101, 99, 101], after=1) == [0]
    assert desk.fired([101], after=60) == [0], "still true after the cooldown"


def test_a_rule_can_wait_for_a_new_crossing(desk: Desk) -> None:
    desk.add(ABOVE_100, fire_if_already_true=False)
    assert desk.fired([105, 106]) == []
    desk.restart()
    assert desk.fired([106, 99, 101, 99, 101]) == [2]


def test_a_firing_writes_one_notification_and_one_audit_entry(desk: Desk) -> None:
    rule_id = desk.add(ABOVE_100, channels=["in_app", "telegram"])
    desk.send(101)
    assert len(desk.db.all("SELECT * FROM notifications")) == 1
    assert len(desk.db.all("SELECT * FROM deliveries WHERE status='pending'")) == 2
    assert [e.action for e in desk.audit.entries(object_id=rule_id)] == [
        "alert.done",
        "alert.fired",
        "alert.created",
    ]
    assert desk.audit.first_broken_seq() is None


# --- restarts and two engines


def test_a_restart_does_not_repeat_an_alert(desk: Desk) -> None:
    desk.add(ABOVE_100, repeat="every")
    assert desk.fired([101]) == [0]
    desk.restart()
    assert desk.fired([102, 99, 101]) == [2]


def test_quotes_delivered_again_after_a_restart_do_not_fire_again(desk: Desk) -> None:
    desk.add(ABOVE_100, repeat="every")
    assert desk.send(101)
    fired_at = desk.clock.now()
    desk.send(99)
    desk.restart()
    assert desk.engine.on_quote(desk.quote(101, at=fired_at)).firings == ()
    assert len(desk.send(101)) == 1


def test_quotes_from_before_a_rearm_do_not_fire_again_after_a_restart(desk: Desk) -> None:
    desk.add(ABOVE_100, repeat="every")
    assert desk.send(104)
    desk.send(104)
    held_at = desk.clock.now()  # Still above the level: nothing new to say.
    desk.send(95)
    desk.restart()
    assert desk.engine.on_quote(desk.quote(104, at=held_at)).firings == ()
    assert len(desk.send(101)) == 1


def test_a_rearmed_rule_stays_rearmed_over_a_restart(desk: Desk) -> None:
    desk.add(ABOVE_100, repeat="every")
    assert desk.fired([101, 99]) == [0]
    desk.restart()
    assert desk.fired([101]) == [0]


def test_two_engines_on_one_file_fire_once(desk: Desk) -> None:
    desk.add(ABOVE_100, repeat="every")
    other = desk.twin()
    quote = desk.quote(101)
    fired = [*desk.engine.on_quote(quote).firings, *other.engine.on_quote(quote).firings]
    assert len(fired) == len(desk.saved()) == 1


@contextmanager
def writes_fail(desk: Desk) -> Iterator[None]:
    other = sqlite3.connect(desk.path, isolation_level=None)
    desk.db.execute("PRAGMA busy_timeout=1")
    other.execute("BEGIN IMMEDIATE")
    try:
        yield
    finally:
        other.execute("ROLLBACK")
        other.close()


def test_a_failed_save_is_tried_again(desk: Desk) -> None:
    desk.add(ABOVE_100)
    with writes_fail(desk):
        assert desk.send(101) == ()
        assert not desk.engine.storage_ok
    assert desk.saved() == ()
    assert len(desk.send(101)) == 1
    assert desk.engine.storage_ok


def test_health_recovers_once_the_database_takes_writes_again(desk: Desk) -> None:
    desk.add(ABOVE_100)
    with writes_fail(desk):
        desk.send(101)
        desk.engine.tick()
        assert not desk.engine.storage_ok
    desk.engine.tick()
    assert desk.engine.storage_ok


def test_a_rule_changed_by_another_process_never_fires_the_old_way(desk: Desk) -> None:
    rule_id = desk.add(ABOVE_100)
    desk.twin().store.pause(rule_id, "arun")
    assert desk.send(101) == ()
    desk.engine.tick()
    desk.twin().store.resume(rule_id, "arun")
    desk.engine.tick()
    assert len(desk.send(101)) == 1


def test_adding_a_rule_leaves_the_others_as_they_were(desk: Desk) -> None:
    desk.add({"kind": "percent_move", "pct": "2", "window_seconds": 60})
    desk.send(100)
    desk.add(ABOVE_100, name="another")
    assert [f.title for f in desk.send(98)] == ["RELIANCE is down 2.00% in 1 min, at ₹98.00"]


def test_a_finished_rule_can_be_switched_on_again(desk: Desk) -> None:
    rule_id = desk.add(ABOVE_100)
    assert desk.fired([101]) == [0]
    desk.store.resume(rule_id, "arun")
    desk.engine.refresh()
    assert desk.fired([101]) == [0]


def test_a_gap_through_the_level_at_the_open_is_a_new_crossing(desk: Desk) -> None:
    desk.clock.set(ist(DAY, 16))
    desk.add(ABOVE_100, fire_if_already_true=False)
    desk.clock.set(ist(date(2026, 12, 23), 9, 15))
    assert len(desk.send(105, prev_close=Decimal(90))) == 1


def test_a_level_held_since_the_previous_close_is_not_a_new_crossing(desk: Desk) -> None:
    desk.clock.set(ist(DAY, 16))
    desk.add(ABOVE_100, fire_if_already_true=False)
    desk.clock.set(ist(date(2026, 12, 23), 9, 15))
    assert desk.send(105, prev_close=Decimal(101)) == ()


def test_without_a_previous_close_a_waiting_rule_waits_for_a_crossing(desk: Desk) -> None:
    desk.clock.set(ist(DAY, 16))
    desk.add(ABOVE_100, fire_if_already_true=False)
    desk.clock.set(ist(date(2026, 12, 23), 9, 15))
    assert desk.send(105) == (), "it may have been there since yesterday"
    desk.send(99)
    assert len(desk.send(101)) == 1


@pytest.mark.parametrize("repeat", ["once", "every"])
def test_a_move_already_made_today_does_not_hide_tomorrows(desk: Desk, repeat: str) -> None:
    move = {"kind": "percent_move", "pct": "3", "direction": "up"}
    desk.add(move, repeat=repeat, fire_if_already_true=False)
    assert desk.fired([104, 105], prev_close=Decimal(100)) == []
    desk.clock.set(ist(date(2026, 12, 23), 9, 20))
    assert desk.fired([109, 109.5], prev_close=Decimal(105)) == [0]


def test_an_expired_rule_is_quiet(desk: Desk) -> None:
    rule_id = desk.add(ABOVE_100, expires_at=desk.clock.now() + timedelta(seconds=5))
    desk.clock.advance(timedelta(seconds=5))
    assert desk.send(101) == ()
    desk.engine.tick()
    assert desk.store.require(rule_id).status == "done"


# --- prices that must not fire


def test_doubtful_quotes_are_ignored(desk: Desk) -> None:
    desk.add(ABOVE_100)
    now = desk.clock.now()
    gate = {
        "stale": desk.quote(101, now - timedelta(seconds=11)),
        "future": desk.quote(101, now + timedelta(seconds=3)),
        "bad_time": desk.quote(101, now.replace(tzinfo=None), received_ts=now),
        "bad_price": desk.quote("NaN"),
    }
    for reason, quote in gate.items():
        assert desk.engine.on_quote(quote).gate == reason
    assert desk.engine.on_quote(desk.quote(0)).gate == "bad_price"
    assert desk.engine.on_quote(desk.quote(-1)).gate == "bad_price"
    assert desk.saved() == ()


def test_late_and_repeated_quotes_are_ignored(desk: Desk) -> None:
    desk.add(ABOVE_100, repeat="every")
    now = desk.clock.now()
    assert desk.engine.on_quote(desk.quote(99)).gate == "accepted"
    assert desk.engine.on_quote(desk.quote(99)).gate == "duplicate"
    assert desk.engine.on_quote(desk.quote(101, now - timedelta(seconds=1))).gate == "late"
    assert desk.saved() == ()
    same_second = desk.engine.on_quote(desk.quote(101))
    assert same_second.gate == "accepted" and len(same_second.firings) == 1


@pytest.mark.parametrize(
    ("at", "gate"),
    [
        (ist(DAY, 9, 14, 59), "market_closed"),
        (ist(DAY, 9, 15), "accepted"),
        (ist(DAY, 15, 30), "accepted"),
        (ist(DAY, 15, 30, 1), "market_closed"),
        (ist(HOLIDAY, 11), "market_closed"),
        (ist(date(2026, 12, 26), 11), "market_closed"),
        # 09:20 IST is 03:50 UTC, and 04:00 IST on Tuesday is still Monday in UTC.
        (datetime(2026, 12, 22, 3, 50, tzinfo=UTC), "accepted"),
        (datetime(2026, 12, 21, 22, 30, tzinfo=UTC), "market_closed"),
    ],
)
def test_only_market_hours_count(desk: Desk, at: datetime, gate: str) -> None:
    desk.add(ABOVE_100)
    desk.clock.set(at)
    result = desk.engine.on_quote(desk.quote(101))
    assert (result.gate, len(result.firings)) == (gate, int(gate == "accepted"))


def test_sample_prices_never_use_up_a_real_alert(desk: Desk) -> None:
    rule_id = desk.add(ABOVE_100)
    sample = desk.send(101, is_sample=True)
    assert [f.is_sample for f in sample] == [True]
    row = desk.db.one("SELECT title FROM notifications")
    assert row is not None and row["title"].startswith("[SAMPLE] ")
    assert desk.store.require(rule_id).status == "active"
    assert desk.send(102, is_sample=True) == ()
    desk.restart()
    assert desk.send(102, is_sample=True) == ()
    assert [f.is_sample for f in desk.send(101)] == [False]


# --- percent moves


@pytest.mark.parametrize(
    "trigger",
    [BELOW_100, {"kind": "percent_move", "pct": "3", "direction": "down"}],
    ids=["level", "move"],
)
def test_an_alert_on_a_very_large_jump_says_it_may_be_a_bonus(
    desk: Desk, trigger: dict[str, Any]
) -> None:
    desk.add(trigger)
    (firing,) = desk.send(50, prev_close=Decimal(101))
    assert "split or bonus" in firing.title


def test_an_ordinary_alert_says_nothing_about_a_bonus(desk: Desk) -> None:
    desk.add(BELOW_100)
    (firing,) = desk.send(99, prev_close=Decimal(101))
    assert "bonus" not in firing.title


def test_a_move_from_the_previous_close(desk: Desk) -> None:
    desk.add({"kind": "percent_move", "pct": "3", "direction": "down"}, repeat="every")
    assert desk.fired([97], prev_close=None) == []
    close = Decimal(100)
    assert desk.fired([104, 97.01, 97, 96, 97.5, 97, 98, 97], prev_close=close) == [2, 7]


def test_the_same_condition_on_the_next_day_is_a_new_alert(desk: Desk) -> None:
    desk.add({"kind": "percent_move", "pct": "3", "direction": "up"}, repeat="every")
    assert desk.fired([104, 105], prev_close=Decimal(100)) == [0]
    desk.clock.set(ist(date(2026, 12, 23), 9, 20))
    assert desk.fired([109, 109.5], prev_close=Decimal(105)) == [0]


def test_a_window_move_uses_only_the_window(desk: Desk) -> None:
    desk.add({"kind": "percent_move", "pct": "2", "window_seconds": 60})
    assert desk.fired([100, 99, 98.5], after=35) == [], "the fall took longer than a minute"
    assert desk.fired([97.02], after=20) == [0], "2 percent below 99, 55 seconds ago"


def test_an_outage_or_a_night_is_not_a_sudden_move(desk: Desk) -> None:
    desk.add({"kind": "percent_move", "pct": "2", "window_seconds": 3600})
    desk.send(100)
    assert desk.fired([90], after=3700) == []
    desk.clock.set(ist(date(2026, 12, 23), 9, 15))
    assert desk.fired([80]) == []


def test_a_restart_in_the_middle_of_a_move_does_not_repeat_it(desk: Desk) -> None:
    desk.add({"kind": "percent_move", "pct": "2", "window_seconds": 300}, repeat="every")
    assert desk.fired([100, 98]) == [1]
    desk.restart()
    assert desk.fired([97.9, 95.9]) == []


# --- volume


def volume_bars(desk: Desk, volumes: list[int]) -> list[int]:
    """Three quotes for each one-minute bar from the open. Returns the bars that fired."""
    desk.clock.set(ist(DAY, 9, 15) - timedelta(seconds=10))
    total, fired = 0, []
    for i, volume in enumerate(volumes):
        for part in (0.25, 0.5, 1):
            now = total + int(volume * part)
            if desk.send(100, after=20, day_volume=now) and i not in fired:
                fired.append(i)
        total += volume
    return fired


VOLUME = {"kind": "volume_jump", "multiple": 5, "interval": "1m", "min_bars": 3}


def test_a_volume_jump_shows_before_its_bar_ends(desk: Desk) -> None:
    desk.add(VOLUME)
    assert volume_bars(desk, [1000, 1000, 1000, 4900]) == [], "under 5 times the average"
    now = desk.clock.now()
    fired = desk.send(100, after=5, day_volume=3000 + 4900 + 9000)
    assert len(fired) == 1
    assert fired[0].market_at == now + timedelta(seconds=5) < ist(DAY, 9, 20)


def test_a_volume_jump_fires_once_until_volume_calms_down(desk: Desk) -> None:
    desk.add(VOLUME, repeat="every")
    volumes = [1000, 1000, 1000, 20_000, 90_000, 1000, 1000, 90_000]
    assert volume_bars(desk, volumes) == [3, 7]
    assert "times the recent average" in desk.saved()[0].title


def test_volume_after_an_outage_is_not_a_jump(desk: Desk) -> None:
    desk.add(VOLUME)
    volume_bars(desk, [1000] * 5)
    # Ten quiet minutes' worth of volume arrives in one quote.
    assert desk.fired([100], after=600, day_volume=60_000) == []


# --- indicators


def minute_closes(desk: Desk, closes: list[Any], start: datetime) -> list[int]:
    """One quote 55 seconds into each minute. Returns the bars whose close fired."""
    fired = []
    for i, close in enumerate(closes):
        desk.clock.set(start + timedelta(minutes=i, seconds=55))
        assert desk.engine.on_quote(desk.quote(close)).firings == (), "only a closed bar counts"
        desk.clock.set(start + timedelta(minutes=i + 1, seconds=3))
        if desk.engine.tick():
            fired.append(i)
    return fired


SMA3 = {"kind": "indicator", "indicator": "sma", "side": "above", "period": 3, "interval": "1m"}


def test_price_over_its_average_fires_at_the_bar_close(desk: Desk) -> None:
    desk.add(SMA3, repeat="every")
    closes = [100, 99, 98, 97, 101, 102, 90, 100]
    assert minute_closes(desk, closes, ist(DAY, 9, 15)) == [4, 7]


def test_an_indicator_survives_a_restart(desk: Desk) -> None:
    desk.add(SMA3)
    assert minute_closes(desk, [100, 99, 98], ist(DAY, 9, 15)) == []
    desk.restart()
    assert minute_closes(desk, [101], ist(DAY, 9, 18)) == [0]


@pytest.mark.parametrize(
    ("history", "fires"), [((100, 90, 80), [0]), ((80, 90, 120), [])], ids=["clear", "active"]
)
def test_saved_bars_say_whether_an_indicator_was_already_true(
    desk: Desk, history: tuple[int, ...], fires: list[int]
) -> None:
    past = [Bar(ist(DAY, 9, 15 + i), Decimal(c), None) for i, c in enumerate(history)]
    desk.engine.seed_bars(STOCK, Interval.M1, past)
    desk.clock.set(ist(DAY, 9, 18))
    desk.add(SMA3, fire_if_already_true=False)
    assert minute_closes(desk, [130], ist(DAY, 9, 18)) == fires


def test_a_cooldown_counts_from_when_the_bar_was_judged(desk: Desk) -> None:
    desk.add({**SMA3, "period": 2}, repeat="every", cooldown_seconds=100)
    closes = [100, 110, 90, 110, 90, 110]
    assert minute_closes(desk, closes, ist(DAY, 9, 15)) == [1, 3, 5], "two minutes apart"


def test_an_indicator_alert_that_could_not_be_saved_is_not_lost(desk: Desk) -> None:
    desk.add(SMA3, repeat="every")
    minute_closes(desk, [100, 99, 98], ist(DAY, 9, 15))
    with writes_fail(desk):
        # The bar at 9:18 fires, and the one at 9:19 says that it is over again.
        assert minute_closes(desk, [101, 50], ist(DAY, 9, 18)) == []
    assert len(desk.engine.tick()) == 1
    assert desk.engine.tick() == ()
    assert minute_closes(desk, [200], ist(DAY, 9, 20)) == [0], "armed again"


def test_reseeding_replaces_prices_from_before_a_split(desk: Desk) -> None:
    days = [date(2026, 12, d) for d in (14, 15, 16, 17, 18, 21)]

    def closes(price: int, on: list[date]) -> list[Bar]:
        return [Bar(ist(d, 9, 15), Decimal(price), None) for d in on]

    desk.engine.seed_bars(STOCK, Interval.D1, closes(1000, days))
    desk.engine.seed_bars(STOCK, Interval.D1, closes(500, days[2:]))
    stored = desk.store.bars(STOCK, Interval.D1, False, 100)
    assert [b.close for b in stored] == [Decimal(500)] * 4


def test_pruning_keeps_the_bars_that_long_averages_need(desk: Desk) -> None:
    old = [Bar(ist(date(2026, 9, 1), 9, 15), Decimal(100), None)]
    for interval in (Interval.M5, Interval.M15, Interval.H1, Interval.D1):
        desk.engine.seed_bars(STOCK, interval, old)
    desk.store.prune_bars(desk.clock.now() - timedelta(days=60))
    left = [i for i in Interval if desk.store.bars(STOCK, i, False, 1)]
    assert left == [Interval.H1, Interval.D1]


def test_an_indicator_starts_over_after_a_hole_in_the_data(desk: Desk) -> None:
    desk.add(SMA3)
    minute_closes(desk, [100, 99, 98], ist(DAY, 9, 15))
    assert minute_closes(desk, [150, 160], ist(DAY, 10, 0)) == []
    assert minute_closes(desk, [170], ist(DAY, 10, 2)) == [0]


def test_a_bar_whose_feed_stopped_is_not_used(desk: Desk) -> None:
    desk.add(SMA3)
    minute_closes(desk, [100, 99, 98], ist(DAY, 9, 15))
    desk.clock.set(ist(DAY, 9, 18, 5))
    desk.engine.on_quote(desk.quote(150))
    desk.clock.set(ist(DAY, 9, 19, 3))
    assert desk.engine.tick() == ()


def test_daily_bars_run_over_a_holiday(desk: Desk) -> None:
    desk.add({**SMA3, "interval": "1d"})
    days = [date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23)]
    past = [Bar(ist(d, 9, 15), Decimal(c), None) for d, c in zip(days, [100, 99, 98], strict=True)]
    desk.engine.seed_bars(STOCK, Interval.D1, past)
    desk.clock.set(ist(date(2026, 12, 24), 15, 29))
    desk.send(98)
    desk.clock.set(ist(date(2026, 12, 24), 15, 31))
    assert desk.engine.tick() == (), "98 is not above its average"
    # Friday is a holiday, so Monday is the next session and no bar is missing.
    desk.clock.set(ist(date(2026, 12, 28), 15, 29))
    desk.send(120)
    desk.clock.set(ist(date(2026, 12, 28), 15, 31))
    assert len(desk.engine.tick()) == 1


# --- news


def test_an_event_fires_once_however_often_it_arrives(desk: Desk) -> None:
    desk.add({"kind": "event", "keywords": ["fire"]}, repeat="every")
    assert len(desk.engine.on_event(event(desk.clock))) == 1
    assert desk.engine.on_event(event(desk.clock)) == ()
    desk.restart()
    assert desk.engine.on_event(event(desk.clock)) == ()
    assert len(desk.engine.on_event(event(desk.clock, "n2"))) == 1


def test_events_that_arrive_together_all_fire(desk: Desk) -> None:
    desk.add({"kind": "event", "keywords": ["fire"]}, repeat="every")
    first, second = event(desk.clock, "n1"), event(desk.clock, "n2")
    desk.clock.advance(timedelta(milliseconds=5))
    assert len(desk.engine.on_event(first)) == 1
    desk.clock.advance(timedelta(milliseconds=5))
    assert len(desk.engine.on_event(second)) == 1


@pytest.mark.parametrize(
    ("trigger", "fields", "fires"),
    [
        ({"keywords": ["FIRE"]}, {}, True),
        ({"keywords": ["fir"]}, {}, False),
        ({"keywords": ["reliance plant"]}, {}, True),
        ({"keywords": ["आग"]}, {"headline": "रिफाइनरी में आग"}, True),
        ({"min_severity": 0.5}, {"severity": 0.5}, True),
        ({"min_severity": 0.5}, {"severity": float("nan")}, False),
        ({"kinds": ["macro"]}, {}, False),
        ({"tags": ["oil", "gas"]}, {"tags": frozenset({"gas"})}, True),
        ({"tags": ["oil"], "verified_only": True}, {"tags": frozenset({"oil"})}, False),
    ],
)
def test_event_filters(
    desk: Desk, trigger: dict[str, Any], fields: dict[str, Any], fires: bool
) -> None:
    desk.add({"kind": "event", **trigger})
    assert bool(desk.engine.on_event(event(desk.clock, **fields))) is fires


def test_old_events_and_other_stocks_are_ignored(desk: Desk) -> None:
    desk.add({"kind": "event", "keywords": ["fire"]}, instrument_id=STOCK)
    old = desk.clock.now() - timedelta(hours=7)
    assert desk.engine.on_event(event(desk.clock, occurred_at=old)) == ()
    assert desk.engine.on_event(event(desk.clock, "n2", instruments=("NSE:TCS",))) == ()
    assert len(desk.engine.on_event(event(desk.clock, "n3"))) == 1


def test_news_works_when_the_market_is_closed(desk: Desk) -> None:
    desk.add({"kind": "event", "keywords": ["fire"]})
    desk.clock.set(ist(HOLIDAY, 22))
    assert len(desk.engine.on_event(event(desk.clock))) == 1


def test_a_failed_event_save_is_raised_and_can_be_sent_again(desk: Desk) -> None:
    desk.add({"kind": "event", "keywords": ["fire"]})
    with writes_fail(desk), pytest.raises(sqlite3.OperationalError):
        desk.engine.on_event(event(desk.clock))
    assert len(desk.engine.on_event(event(desk.clock))) == 1


# --- crossings, as against being past a level


def level(side: str) -> dict[str, Any]:
    return {"kind": "price_level", "side": side, "level": "100"}


@pytest.mark.parametrize(
    ("side", "every", "once"),
    [("crossing_up", [2, 5], [2]), ("crossing_down", [4], [4]), ("crossing", [2, 4, 5], [2])],
)
def test_a_crossing_fires_only_on_the_way_through(
    desk: Desk, side: str, every: list[int], once: list[int]
) -> None:
    desk.add(level(side), repeat="every")
    desk.add(level(side), repeat="once")
    prices = [98, 99, 101, 102, 98, 103]
    firings = [desk.send(price) for price in prices]
    assert [i for i, fired in enumerate(firings) if fired] == every
    assert [i for i, fired in enumerate(firings) if len(fired) == 2] == once


@pytest.mark.parametrize("side", ["crossing_up", "crossing"])
def test_a_price_already_past_the_level_is_no_crossing(desk: Desk, side: str) -> None:
    desk.add(level(side), repeat="every")
    assert desk.fired([105, 106]) == []
    desk.restart()
    assert desk.fired([107]) == []


def test_a_crossing_says_which_way(desk: Desk) -> None:
    desk.add(level("crossing"), repeat="every")
    desk.fired([99, 101, 98])
    assert {firing.title for firing in desk.saved()} == {
        "RELIANCE rose to ₹101.00, crossing ₹100.00",
        "RELIANCE fell to ₹98.00, crossing ₹100.00",
    }


def test_a_crossing_while_the_app_was_off_is_seen_afterwards(desk: Desk) -> None:
    desk.add(level("crossing"), repeat="every")
    assert desk.fired([99]) == []
    desk.restart()
    assert desk.fired([101, 102]) == [0]
    desk.restart()
    assert desk.fired([102, 99]) == [1]


def test_a_gap_through_the_level_at_the_open_is_a_crossing_either_way(desk: Desk) -> None:
    desk.clock.set(ist(DAY, 16))
    desk.add(level("crossing"), repeat="every")
    desk.clock.set(ist(date(2026, 12, 23), 9, 15))
    assert desk.fired([95, 94], prev_close=Decimal(105)) == [0]


def test_a_crossing_back_inside_the_cooldown_is_not_reported_late(desk: Desk) -> None:
    desk.add(level("crossing"), repeat="every", cooldown_seconds=60)
    assert desk.fired([99, 101, 99, 101]) == [1]
    assert desk.fired([101], after=60) == [], "back where the last alert left it"


@pytest.mark.parametrize(
    ("side", "bars"),
    [("crossing_up", [4, 7]), ("crossing_down", [6]), ("crossing", [4, 6, 7])],
)
def test_a_price_crossing_its_average(desk: Desk, side: str, bars: list[int]) -> None:
    desk.add({**SMA3, "side": side}, repeat="every")
    closes = [100, 99, 98, 97, 101, 102, 90, 100]
    assert minute_closes(desk, closes, ist(DAY, 9, 15)) == bars


def test_a_crossing_back_before_the_first_was_saved_is_told_too(desk: Desk) -> None:
    desk.add({**SMA3, "side": "crossing"}, repeat="every")
    assert minute_closes(desk, [100, 99, 98, 97], ist(DAY, 9, 15)) == []
    with writes_fail(desk):
        assert minute_closes(desk, [101, 90], ist(DAY, 9, 19)) == []
    assert minute_closes(desk, [80, 70], ist(DAY, 9, 21)) == [0]
    assert len(desk.saved()) == 2
    down, up = desk.saved()
    assert "crossing above its SMA(3)" in up.title and "crossing below" in down.title


def test_a_fast_average_crossing_a_slow_one(desk: Desk) -> None:
    desk.add({**SMA3, "side": "crossing", "period": 2, "slow_period": 3}, repeat="every")
    closes = [100, 99, 98, 97, 101, 102, 90, 80]
    assert minute_closes(desk, closes, ist(DAY, 9, 15)) == [4, 6]
    down, up = desk.saved()
    assert "crossing above its SMA(3) of" in up.title
    assert "crossing below its SMA(3) of" in down.title


def test_a_close_over_the_upper_bollinger_band(desk: Desk) -> None:
    band = {**SMA3, "indicator": "bollinger_upper", "period": 6}
    desk.add(band)
    assert minute_closes(desk, [100] * 6 + [101, 100], ist(DAY, 9, 15)) == [6]
    assert "above its upper Bollinger band(6) of" in desk.saved()[0].title


# --- a person's own message


def test_a_message_is_filled_in_and_comes_first(desk: Desk) -> None:
    text = "{{ticker}} on {{ exchange }} hit {{close}} (level {{level}}) at {{time}}"
    desk.add(level("crossing_up"), message=text, name="{{price}}")
    desk.fired([99, 101])
    first, *rest = desk.saved()[0].body.split("\n")
    assert first == "RELIANCE on NSE hit 101 (level 100) at 2026-12-22T04:30:02Z"
    assert rest, "what the app says about the alert is still there"


def test_a_value_that_looks_like_a_placeholder_stays_text(desk: Desk) -> None:
    desk.add(level("crossing_up"), message="{{name}}", name="{{price}}")
    desk.fired([99, 101])
    assert desk.saved()[0].body.startswith("{{price}}\n")


@pytest.mark.parametrize("name", ["volume", "secret", "", "name.__class__"])
def test_a_placeholder_that_can_not_be_filled_in_is_refused(name: str) -> None:
    with pytest.raises(ValueError, match="can't fill in"):
        AlertSpec.model_validate(
            {
                "name": "x",
                "instrument_id": STOCK,
                "trigger": ABOVE_100,
                "message": f"now {{{{{name}}}}}",
            }
        )


# --- rules


def test_the_same_active_rule_is_not_added_twice(desk: Desk) -> None:
    assert desk.add(ABOVE_100) == desk.add(ABOVE_100)
    assert len(desk.store.list()) == 1
    quiet = {"start": "22:00", "end": "07:00"}
    assert desk.add(ABOVE_100, quiet=quiet) == desk.add(ABOVE_100, quiet=quiet)
    assert len(desk.store.list()) == 2


def test_a_rule_saved_before_quiet_times_existed_is_not_added_twice(desk: Desk) -> None:
    saved = (
        '{"channels":["in_app"],"cooldown_seconds":0,"expires_at":null,'
        '"fire_if_already_true":true,"instrument_id":"NSE:RELIANCE","name":"test",'
        '"repeat":"once","severity":"info","trigger":{"kind":"price_level","level":"100",'
        '"rearm_pct":"0.1","side":"above"}}'
    )
    desk.db.execute("INSERT INTO alert_rules VALUES ('old',1,'active',?,0,0)", (saved,))
    assert desk.add(ABOVE_100) == "old"


@pytest.mark.parametrize(
    "change",
    [
        {"instrument_id": None},
        {"instrument_id": "RELIANCE"},
        {"trigger": {**ABOVE_100, "level": "0"}},
        {"trigger": {"kind": "event"}, "instrument_id": None},
        {"trigger": {"kind": "indicator", "indicator": "rsi", "side": "above"}},
        {"trigger": {**SMA3, "level": 5}},
        {"trigger": {**SMA3, "slow_period": 3}},
        {"trigger": {**SMA3, "indicator": "rsi", "level": 50, "slow_period": 20}},
        {"trigger": {**ABOVE_100, "side": "sideways"}},
        {"message": "x" * 501},
        {"channels": []},
        {"order": "buy"},
    ],
)
def test_a_rule_that_makes_no_sense_is_refused(change: dict[str, Any]) -> None:
    good = {"name": "x", "instrument_id": STOCK, "trigger": ABOVE_100}
    AlertSpec.model_validate(good)
    with pytest.raises(ValueError):
        AlertSpec.model_validate({**good, **change})


# --- any price path


@settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(prices=st.lists(st.integers(95, 105), max_size=40), restarts=st.sets(st.integers(0, 39)))
def test_alerts_match_a_simple_model_with_restarts_anywhere(
    tmp_path_factory: pytest.TempPathFactory, prices: list[int], restarts: set[int]
) -> None:
    clock = ManualClock(ist(DAY, 10))
    path = tmp_path_factory.mktemp("model") / "m.db"
    desk = Desk(path, SessionCalendar(covered_years=[2026]), clock)
    desk.add(ABOVE_100, repeat="every")
    armed, expected, fired = True, [], []
    for i, price in enumerate(prices):
        if i in restarts:
            desk.restart()
        if desk.send(price):
            fired.append(i)
        if price >= 100 and armed:
            expected.append(i)
        armed = price < 100
    desk.db.close()
    assert fired == expected


@pytest.mark.parametrize("read", ["require", "state"])
def test_a_reload_that_fails_partway_keeps_the_rules_and_is_tried_again(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, read: str
) -> None:
    desk.add(ABOVE_100, repeat="every")
    desk.twin().add(BELOW_100, repeat="every")

    def fail(*args: object) -> None:
        raise sqlite3.OperationalError("disk I/O error")

    with monkeypatch.context() as patch:
        patch.setattr(desk.store, read, fail)
        with pytest.raises(sqlite3.OperationalError):
            desk.engine.tick()
    assert len(desk.send(101)) == 1, "the rule that was loaded still works"
    desk.engine.tick()
    assert len(desk.send(99)) == 1, "the new rule is loaded"


# --- speed


@pytest.mark.latency
def test_the_alert_path_is_fast(desk: Desk) -> None:
    """50 rules on one stock. The limits are far above a normal run, to stay calm on a busy CI."""
    for i in range(20):
        desk.store.create(_spec({**ABOVE_100, "level": str(1000 + i)}), "t")
        desk.store.create(_spec({"kind": "percent_move", "pct": str(20 + i)}), "t")
    for i in range(10):
        desk.store.create(
            _spec({"kind": "percent_move", "pct": str(20 + i), "window_seconds": 60}), "t"
        )
    desk.engine.refresh()
    quiet = _timings(desk, [100 + i % 7 for i in range(3000)])
    assert desk.saved() == ()
    assert statistics.median(quiet) < 0.001
    assert statistics.quantiles(quiet, n=100)[98] < 0.005

    rule_id = desk.add({**ABOVE_100, "level": "110"}, repeat="every")
    both = _timings(desk, [100, 111] * 100)
    assert len(desk.store.firings(rule_id=rule_id, limit=1000)) == len(desk.saved()) == 100
    fires = both[1::2]
    assert statistics.median(fires) < 0.05, "a firing is saved to disk, outbox included"
    print(
        f"\nquiet quote p50 {statistics.median(quiet) * 1e6:.0f} us,"
        f" p99 {statistics.quantiles(quiet, n=100)[98] * 1e6:.0f} us;"
        f" firing p50 {statistics.median(fires) * 1e3:.2f} ms,"
        f" p99 {statistics.quantiles(fires, n=100)[98] * 1e3:.2f} ms"
    )


def _spec(trigger: dict[str, Any]) -> AlertSpec:
    return AlertSpec.model_validate({"name": "t", "instrument_id": STOCK, "trigger": trigger})


def _timings(desk: Desk, prices: list[int]) -> list[float]:
    import time

    taken = []
    for price in prices:
        desk.clock.advance(timedelta(milliseconds=100))
        quote = desk.quote(price, prev_close=Decimal(100), day_volume=1)
        start = time.perf_counter()
        desk.engine.on_quote(quote)
        taken.append(time.perf_counter() - start)
    return taken
