"""Events reach the alerts once each, also across restarts, and an announcement has a day only."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest

from alert_support import STOCK, Desk, event
from conftest import ist
from harness_monitoring.calendar import SessionCalendar
from harness_monitoring.clock import ManualClock
from harness_monitoring.service import MonitoringService
from harness_monitoring.tools import MonitoringToolError, MonitoringTools
from test_alert_account_feed_quiet import NEXT_DAY, account
from test_service import FakeHistory

FILED = {"kind": "event", "kinds": ["announcement"]}


@pytest.fixture
def service(
    db_path: Path, calendar: SessionCalendar, clock: ManualClock
) -> Iterator[MonitoringService]:
    made = MonitoringService(db_path, calendar, FakeHistory(), clock=clock)
    yield made
    made.close()


def test_what_was_there_at_the_first_look_is_old(service: MonitoringService) -> None:
    assert service.seen.new("filings", ["a", "b"]) == set()
    assert service.seen.new("filings", ["a", "b", "c"]) == {"c"}
    assert service.seen.new("news", ["c"]) == set(), "each source starts for itself"


def test_a_source_that_starts_empty_has_new_events_later(service: MonitoringService) -> None:
    assert service.seen.new("filings", []) == set()
    assert service.seen.new("filings", ["a"]) == {"a"}


def test_a_handled_event_is_never_new_again(
    service: MonitoringService, db_path: Path, calendar: SessionCalendar, clock: ManualClock
) -> None:
    service.seen.new("filings", [])
    service.seen.handled("filings", ["a"])
    service.seen.handled("filings", ["a"])  # another process was first
    again = MonitoringService(db_path, calendar, FakeHistory(), clock=clock)
    try:
        assert again.seen.new("filings", ["a", "b"]) == {"b"}
        clock.advance(timedelta(days=60))
        again.seen.handled("filings", ["b"])  # old ones are cleared away, the start is kept
        assert again.seen.new("filings", ["c"]) == {"c"}
    finally:
        again.close()


def test_an_announcement_of_the_weekend_still_counts(
    db_path: Path, calendar: SessionCalendar, clock: ManualClock
) -> None:
    desk = Desk(db_path, calendar, clock)
    desk.add(FILED, instrument_id=STOCK, repeat="every")
    made = clock.now() - timedelta(days=3)
    filed = {"kind": "announcement", "headline": "RELIANCE: Outcome", "verified": True}
    (firing,) = desk.engine.on_event(
        event(clock, "f1", occurred_at=made, day_only=True, source="NSE announcements", **filed)
    )
    assert firing.title == "Announcement: RELIANCE: Outcome"
    assert firing.body.startswith("Reported by NSE announcements, 19 Dec 2026. Confirmed.")
    old = clock.now() - timedelta(days=9)
    assert desk.engine.on_event(event(clock, "f2", occurred_at=old, day_only=True, **filed)) == ()


def test_news_says_why_it_bears_on_the_stock_of_the_alert(
    db_path: Path, calendar: SessionCalendar, clock: ManualClock
) -> None:
    desk = Desk(db_path, calendar, clock)
    desk.add({"kind": "event"}, instrument_id=STOCK)
    (firing,) = desk.engine.on_event(event(clock, reasons={STOCK: "Crude oil up: costs rise"}))
    assert "\nWhy: Crude oil up: costs rise" in firing.body


def test_the_loss_of_a_close_counts_until_the_next_session_opens(
    db_path: Path, calendar: SessionCalendar, clock: ManualClock
) -> None:
    desk = Desk(db_path, calendar, clock)
    desk.add({"kind": "daily_loss"}, repeat="every")
    day = calendar.local_date(clock.now())
    clock.set(ist(NEXT_DAY, 8))  # prices that came late
    (firing,) = desk.engine.on_account(account(desk, 26_000, session=day))
    assert firing.title.startswith("The loss of 22 Dec is ₹26,000.00")
    desk.restart()
    assert desk.engine.on_account(account(desk, 27_000, session=day)) == ()
    clock.set(ist(NEXT_DAY, 10))
    assert desk.engine.on_account(account(desk, 27_000, session=day)) == (), "now it is an old one"
    assert len(desk.engine.on_account(account(desk, 26_000))) == 1, "a new session, a new loss"


def test_with_daily_prices_news_and_the_loss_are_still_watched(service: MonitoringService) -> None:
    tools = MonitoringTools(service, closes_only=True)
    on = {"name": "x", "instrument_id": STOCK, "trigger": FILED}
    assert tools.call("create_alert", on, actor="a").data["alert"]["status"] == "active"
    loss = {"name": "x", "trigger": {"kind": "daily_loss"}}
    assert tools.call("create_alert", loss, actor="a").data["alert"]["status"] == "active"
    forecast = {**on, "trigger": {"kind": "forecast_change"}}
    assert tools.call("create_alert", forecast, actor="a").data["alert"]["status"] == "active"
    for about in (on, forecast):
        with pytest.raises(MonitoringToolError, match="NSE shares only"):
            tools.call("create_alert", {**about, "instrument_id": "BSE:TCS"}, actor="a")
