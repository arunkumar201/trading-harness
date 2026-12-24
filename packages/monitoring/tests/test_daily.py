"""Alerts that are checked once a day, on the session's closing prices."""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from alert_support import STOCK, Desk
from conftest import ist
from harness_monitoring.alerts.engine import AlertEngine
from harness_monitoring.alerts.store import Firing
from harness_monitoring.calendar import CalendarError, SessionCalendar
from harness_monitoring.clock import ManualClock
from harness_monitoring.daily import DayCheck
from harness_monitoring.notify.outbox import Outbox
from harness_monitoring.service import MonitoringService
from harness_monitoring.tools import MonitoringToolError, MonitoringTools

DAY = date(2026, 12, 22)
NEXT = date(2026, 12, 23)
ABOVE = {"kind": "price_level", "side": "above", "level": "100"}
MOVE = {"kind": "percent_move", "direction": "either", "pct": "5"}
VOLUME = {"kind": "volume_jump", "multiple": 3, "interval": "1d"}


@pytest.fixture
def desk(db_path: Path, calendar: SessionCalendar, clock: ManualClock) -> Desk:
    """The rules are made on the day before the first session that is checked."""
    clock.set(ist(date(2026, 12, 21), 20))
    return Desk(db_path, calendar, clock)


def check(
    desk: Desk, price: Any, day: date = DAY, *, now: datetime | None = None, **fields: Any
) -> tuple[Firing, ...]:
    """The worker's look in the evening of ``day``, as a process of its own."""
    desk.clock.set(now or ist(day, 18, 30))
    fields = {"prev_close": Decimal(99), "source": "NSE", **fields}
    with DayCheck(desk.path, desk.calendar, desk.clock, day) as found:
        return found.check(STOCK, Decimal(str(price)), **fields)


def test_a_crossed_level_raises_one_alert_that_names_the_day(desk: Desk) -> None:
    rule = desk.add(ABOVE)
    (fired,) = check(desk, 101, note="What the company said.")
    assert fired.title == "RELIANCE is at ₹101.00, at or above ₹100.00 (close of 22 Dec 2026)"
    assert fired.body == (
        "Checked once, on the close of 22 Dec 2026. Source: NSE.\nWhat the company said."
        "\nAlert: test"
    )
    assert fired.market_at == ist(DAY, 15, 30)
    assert desk.store.require(rule).status == "done"
    assert check(desk, 101) == ()
    assert check(desk, 101, NEXT) == ()
    (message,) = desk.db.all("SELECT * FROM notifications")
    assert (message["body"], message["is_sample"]) == (fired.body, 0)


def test_a_day_that_is_checked_again_fires_nothing_more(desk: Desk) -> None:
    for trigger in (ABOVE, MOVE, VOLUME):
        desk.add(trigger, repeat="every")
    day: dict[str, Any] = {"prev_close": Decimal(90), "volume": 400, "volumes": [100] * 5}
    assert len(check(desk, 101, **day)) == 3
    assert check(desk, 101, **day) == ()
    # A move and a volume are new on each day. A level is only crossed again after it ended.
    assert len(check(desk, 101, NEXT, **day)) == 2
    assert check(desk, 101, NEXT, **day) == ()
    assert len(check(desk, 95, date(2026, 12, 24), prev_close=Decimal(101))) == 1
    assert len(check(desk, 101, date(2026, 12, 28), prev_close=Decimal(100))) == 1
    assert len(desk.saved()) == 7


@pytest.mark.parametrize(
    "now",
    [
        ist(NEXT, 9, 15) + timedelta(seconds=1),  # the next session is open
        ist(date(2026, 12, 28), 18),
        ist(DAY, 15, 29),  # not closed yet
    ],
)
def test_old_prices_raise_none(desk: Desk, now: datetime) -> None:
    desk.add(ABOVE)
    assert check(desk, 101, now=now) == ()
    assert desk.saved() == ()


def test_a_close_is_news_over_a_holiday_and_a_weekend(desk: Desk) -> None:
    desk.add(ABOVE)
    # Friday 25 December is a holiday here, so the next session opens on Monday.
    assert check(desk, 101, date(2026, 12, 24), now=ist(date(2026, 12, 28), 9))


def test_a_day_without_a_session_is_refused(desk: Desk) -> None:
    with pytest.raises(CalendarError):
        DayCheck(desk.path, desk.calendar, desk.clock, date(2026, 12, 25))


def test_the_days_move_needs_the_close_before(desk: Desk) -> None:
    desk.add(MOVE)
    assert check(desk, 94, prev_close=None) == ()
    (fired,) = check(desk, 94, prev_close=Decimal(100))
    assert fired.title.startswith("RELIANCE is down 6.00% from the previous close, at ₹94.00")


def test_the_days_volume_beside_the_sessions_before(desk: Desk) -> None:
    desk.add(VOLUME, repeat="every")
    assert check(desk, 99, volume=900, volumes=[100] * 4) == (), "too few sessions"
    assert check(desk, 99, volume=299, volumes=[100] * 5) == ()
    assert check(desk, 99, volume=None, volumes=[100] * 5) == ()
    assert check(desk, 99, volume=5, volumes=[0] * 5) == ()
    # Only the last 20 count.
    (fired,) = check(desk, 99, NEXT, volume=300, volumes=[9_000] * 3 + [100] * 20)
    assert "traded 300 shares, 3.0 times the average of the 20 sessions before" in fired.title


@pytest.mark.parametrize(
    ("made", "before", "fires"),
    [
        (ist(DAY, 11), 99, True),  # crossed at the close that came after
        (ist(DAY, 11), 101, False),  # it was already there
        (ist(DAY, 17), 99, False),  # the close was known by then
    ],
)
def test_a_rule_that_waits_for_a_crossing(
    desk: Desk, made: datetime, before: int, fires: bool
) -> None:
    desk.clock.set(made)
    desk.add(ABOVE, fire_if_already_true=False)
    assert bool(check(desk, 101, prev_close=Decimal(before))) is fires


def test_only_what_a_close_can_answer_is_asked_for(desk: Desk) -> None:
    desk.add(ABOVE)
    desk.add(MOVE | {"window_seconds": 60}, instrument_id="NSE:TCS")
    desk.add(VOLUME | {"interval": "5m"}, instrument_id="NSE:INFY")
    desk.add({"kind": "stale_feed"}, instrument_id="NSE:WIPRO")
    desk.add({"kind": "event", "keywords": ["fire"]})
    with DayCheck(desk.path, desk.calendar, desk.clock, DAY) as found:
        assert found.instruments() == (STOCK,)


def test_what_could_not_be_saved_is_raised_and_fires_at_the_next_try(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second day of a rule also arms it again, which must not be kept without the alert."""
    desk.add(MOVE, repeat="every")
    assert check(desk, 94, prev_close=Decimal(100))

    def full(*_: Any, **__: Any) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    with monkeypatch.context() as patch:
        patch.setattr(Outbox, "enqueue", full)
        with pytest.raises(sqlite3.OperationalError):
            check(desk, 88, NEXT, prev_close=Decimal(94))
    assert len(desk.saved()) == 1
    assert check(desk, 88, NEXT, prev_close=Decimal(94))


def test_a_live_engine_never_judges_a_whole_days_volume(desk: Desk) -> None:
    desk.add(VOLUME)
    desk.clock.set(ist(DAY, 10))
    assert isinstance(desk.engine, AlertEngine)
    assert desk.fired([100, 101], day_volume=10**9) == []


class _NoHistory:
    def daily(self, *_: Any) -> Any:
        raise AssertionError

    def share_ratio(self, *_: Any) -> None:
        return None


@pytest.mark.parametrize(
    ("closes_only", "taken", "refused"),
    [
        (True, VOLUME, VOLUME | {"interval": "5m"}),
        (True, MOVE, MOVE | {"window_seconds": 60}),
        (True, ABOVE, {"kind": "indicator", "indicator": "sma", "side": "above"}),
        (False, VOLUME | {"interval": "5m"}, VOLUME),
    ],
)
def test_a_rule_that_could_never_fire_is_refused(
    desk: Desk, closes_only: bool, taken: dict[str, Any], refused: dict[str, Any]
) -> None:
    service = MonitoringService(desk.path, desk.calendar, _NoHistory(), live_prices=not closes_only)
    try:
        tools = MonitoringTools(service, closes_only=closes_only)
        alert = {"name": "x", "instrument_id": STOCK}
        assert tools.call("create_alert", alert | {"trigger": taken}, actor="arun")
        with pytest.raises(MonitoringToolError, match="never fire"):
            tools.call("create_alert", alert | {"trigger": refused}, actor="arun")
    finally:
        service.close()


def test_no_live_prices_are_no_fault_where_none_are_expected(desk: Desk) -> None:
    desk.add(ABOVE)
    desk.clock.set(ist(DAY, 12))
    names = []
    for live in (True, False):
        service = MonitoringService(
            desk.path, desk.calendar, _NoHistory(), clock=desk.clock, live_prices=live
        )
        report = asyncio.run(service.health.readiness())
        names.append([c.name for c in report.checks if c.status != "ok"])
        service.close()
    assert names == [["price_feed"], []]


def test_a_stock_without_daily_prices_is_refused(desk: Desk) -> None:
    service = MonitoringService(desk.path, desk.calendar, _NoHistory(), live_prices=False)
    try:
        tools = MonitoringTools(service, closes_only=True)
        alert = {"name": "x", "instrument_id": "BSE:RELIANCE", "trigger": ABOVE}
        with pytest.raises(MonitoringToolError, match="NSE shares only"):
            tools.call("create_alert", alert, actor="arun")
    finally:
        service.close()


def test_a_state_that_could_not_be_saved_is_raised(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A level that is no longer crossed arms the rule again. Lost in silence, the next crossing
    would raise nothing."""
    desk.add(ABOVE, repeat="every")
    assert check(desk, 1_000_000)

    def full(*_: Any, **__: Any) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    with monkeypatch.context() as patch:
        patch.setattr(type(desk.engine._store), "save_state", full)  # type: ignore[union-attr]
        with pytest.raises(sqlite3.OperationalError):
            check(desk, 0.01, NEXT)
