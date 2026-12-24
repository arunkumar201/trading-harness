from __future__ import annotations

import asyncio
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from alert_support import DAY, STOCK, event
from conftest import HOLIDAY, ist
from harness_monitoring.calendar import CalendarError, Session, SessionCalendar
from harness_monitoring.clock import ManualClock
from harness_monitoring.notify.email import EmailChannel
from harness_monitoring.notify.settings import NotifySettings
from harness_monitoring.notify.telegram import TelegramChannel
from harness_monitoring.service import MonitoringService
from harness_monitoring.tools import MonitoringToolError, MonitoringTools
from harness_monitoring.types import Quote
from test_forecast_ledger import forecast
from test_forecast_outcomes import FakeHistory, bar

LEVEL = {"kind": "price_level", "side": "above", "level": "1500.50"}


@pytest.fixture
def service(
    db_path: Path, calendar: SessionCalendar, clock: ManualClock
) -> Iterator[MonitoringService]:
    found = MonitoringService(
        db_path,
        calendar,
        FakeHistory(),
        clock=clock,
        channels=[TelegramChannel(NotifySettings.from_env({}).telegram)],
    )
    yield found
    found.close()


@pytest.fixture
def tools(service: MonitoringService) -> MonitoringTools:
    return MonitoringTools(service)


def quote(service: MonitoringService, price: Any, **fields: Any) -> Quote:
    now = service.clock.now()
    values = {"instrument_id": STOCK, "source": "test", **fields}
    return Quote(price=Decimal(str(price)), exchange_ts=now, received_ts=now, **values)


def create(tools: MonitoringTools, **fields: Any) -> dict[str, Any]:
    arguments = {"name": "Breakout", "instrument_id": STOCK, "trigger": LEVEL, **fields}
    alert: dict[str, Any] = tools.call("create_alert", arguments, actor="chat").data["alert"]
    return alert


def test_from_a_chat_request_to_the_browser(
    service: MonitoringService, tools: MonitoringTools
) -> None:
    """The whole path, with the background work running: ask, price, alert, live update."""

    async def scenario() -> tuple[str, float]:
        stop = asyncio.Event()
        running = asyncio.create_task(service.run(stop))
        async with service.inbox.subscribe() as items:
            create(tools)
            await asyncio.sleep(0)
            service.tick()  # sees the rule that the API connection saved
            started = time.perf_counter()
            assert len(service.on_quote(quote(service, "1500.50")).firings) == 1
            item = await asyncio.wait_for(anext(aiter(items)), 5)
            took = time.perf_counter() - started
        stop.set()
        await asyncio.wait_for(running, 10)
        return item.notification.title, took

    title, took = asyncio.run(scenario())
    assert title == "RELIANCE is at ₹1,500.50, at or above ₹1,500.50"
    assert took < 0.5
    listed = tools.call("list_notifications", {"unread_only": True}, actor="chat").data
    assert listed["unread"] == 1
    tools.call(
        "mark_notifications_read",
        {"notification_ids": [listed["notifications"][0]["id"]]},
        actor="chat",
    )
    assert tools.call("list_notifications", {}, actor="chat").data["unread"] == 0


def test_a_broken_thesis_is_saved_and_notified(
    service: MonitoringService, tools: MonitoringTools
) -> None:
    now = service.clock.now()
    condition = {"kind": "adverse_move", "pct": 3}
    service.record_forecast(
        forecast(
            made_at=now,
            data_as_of=now,
            base_day=DAY,
            horizon_sessions=2,
            reference_price="100",
            thesis={"summary": "s", "conditions": [condition]},
        ),
        "prediction",
    )
    service.tick()
    service.on_quote(quote(service, 98))
    assert tools.call("get_forecast", {"forecast_id": "f1"}, actor="a").data["thesis_changes"] == []
    service.on_quote(quote(service, 97))
    service.on_quote(quote(service, 96))
    data = tools.call("get_forecast", {"forecast_id": "f1"}, actor="a").data
    assert data["thesis_status"] == "broken"
    assert len(data["thesis_changes"]) == 1
    assert "97" in data["thesis_changes"][0]["reason"]
    rows = service._api_db.all("SELECT * FROM notifications")
    assert [r["kind"] for r in rows] == ["thesis"]


def test_a_price_that_looks_like_a_bonus_does_not_break_a_forecast_for_good(
    service: MonitoringService, tools: MonitoringTools
) -> None:
    now = service.clock.now()
    condition = {"kind": "adverse_move", "pct": 3}
    service.record_forecast(
        forecast(
            made_at=now,
            data_as_of=now,
            base_day=DAY,
            horizon_sessions=2,
            reference_price="1000",
            thesis={"summary": "s", "conditions": [condition]},
        ),
        "prediction",
    )
    service.tick()
    for price in (500, 499):  # A 1:1 bonus halves the price.
        service.clock.advance(timedelta(seconds=1))  # type: ignore[attr-defined]
        service.on_quote(quote(service, price))
    data = tools.call("get_forecast", {"forecast_id": "f1"}, actor="a").data
    assert data["thesis_status"] == "weakened"
    assert len(data["thesis_changes"]) == 1
    assert "split or a bonus" in data["thesis_changes"][0]["reason"]
    service.clock.advance(timedelta(seconds=1))  # type: ignore[attr-defined]
    service.on_quote(quote(service, 960))  # A price on the old scale: the limit is really broken.
    data = tools.call("get_forecast", {"forecast_id": "f1"}, actor="a").data
    assert data["thesis_status"] == "broken"


def break_a_bullish_forecast(
    db_path: Path, calendar: SessionCalendar, clock: ManualClock, ratio: str | None
) -> Iterator[tuple[MonitoringService, Callable[[int], str]]]:
    """A forecast from 1000 that breaks 3 percent down. ``ratio`` is what the price source
    says about splits and bonuses since then: None when it has no record of them."""
    history = FakeHistory()
    history.ratio = None if ratio is None else Decimal(ratio)
    service = MonitoringService(db_path, calendar, history, clock=clock)
    now = clock.now()
    service.record_forecast(
        forecast(
            made_at=now,
            data_as_of=now,
            base_day=DAY,
            horizon_sessions=2,
            reference_price="1000",
            thesis={"summary": "s", "conditions": [{"kind": "adverse_move", "pct": 3}]},
        ),
        "prediction",
    )
    service.tick()

    def status_at(price: int) -> str:
        clock.advance(timedelta(seconds=1))
        service.on_quote(quote(service, price))
        data = MonitoringTools(service).call("get_forecast", {"forecast_id": "f1"}, actor="a").data
        return str(data["thesis_status"])

    try:
        yield service, status_at
    finally:
        service.close()


breaking = contextmanager(break_a_bullish_forecast)


def next_morning(service: MonitoringService, clock: ManualClock) -> None:
    clock.set(ist(date(2026, 12, 23), 9, 15))
    service.tick()


def test_a_known_bonus_is_taken_out_before_a_forecast_is_judged(
    db_path: Path, calendar: SessionCalendar, clock: ManualClock
) -> None:
    # A 1:4 bonus: four shares become five, so 800 now is 1000 then.
    with breaking(db_path, calendar, clock, "1.25") as (_, status_at):
        assert status_at(800) == "intact"
        assert status_at(775) == "broken", "969 on the old scale"


def test_a_real_gap_counts_from_the_next_session(
    db_path: Path, calendar: SessionCalendar, clock: ManualClock
) -> None:
    with breaking(db_path, calendar, clock, "1") as (service, status_at):
        assert status_at(750) == "weakened", "too sudden to be sure on the day"
        next_morning(service, clock)
        assert status_at(745) == "broken"


@pytest.mark.parametrize("price", [750, 800], ids=["gap", "bonus"])
def test_a_jump_stays_a_warning_when_splits_and_bonuses_are_unknown(
    db_path: Path, calendar: SessionCalendar, clock: ManualClock, price: int
) -> None:
    with breaking(db_path, calendar, clock, None) as (service, status_at):
        assert status_at(price) == "weakened"
        next_morning(service, clock)
        assert status_at(price) == "weakened"


def test_an_alert_can_be_paused_resumed_and_deleted(
    service: MonitoringService, tools: MonitoringTools
) -> None:
    alert_id = create(tools)["id"]
    for enabled, count in ((False, 0), (True, 1)):
        tools.call("set_alert_enabled", {"alert_id": alert_id, "enabled": enabled}, actor="chat")
        service.tick()
        assert len(service.on_quote(quote(service, 1600)).firings) == count
        service.clock.advance(timedelta(seconds=1))  # type: ignore[attr-defined]
    tools.call("delete_alert", {"alert_id": alert_id}, actor="chat")
    assert tools.call("list_alerts", {}, actor="chat").data["alerts"] == []
    with pytest.raises(MonitoringToolError, match="deleted"):
        tools.call("set_alert_enabled", {"alert_id": alert_id, "enabled": True}, actor="chat")
    log = tools.call("list_audit_log", {"object_id": alert_id}, actor="chat").data["entries"]
    assert {e["actor"] for e in log} == {"chat", "alert-engine"}


def test_an_expired_alert_can_not_be_switched_on_again(
    service: MonitoringService, tools: MonitoringTools
) -> None:
    alert_id = create(tools, expires_at="2026-12-22T05:00:00Z")["id"]
    service.clock.advance(timedelta(hours=1))  # type: ignore[attr-defined]
    service.tick()
    with pytest.raises(MonitoringToolError, match="end time"):
        tools.call("set_alert_enabled", {"alert_id": alert_id, "enabled": True}, actor="chat")


def test_a_locked_database_does_not_break_the_price_feed(
    service: MonitoringService, tools: MonitoringTools, db_path: Path
) -> None:
    now = service.clock.now()
    condition = {"kind": "adverse_move", "pct": 3}
    service.record_forecast(
        forecast(
            made_at=now,
            data_as_of=now,
            base_day=DAY,
            horizon_sessions=2,
            reference_price="100",
            thesis={"summary": "s", "conditions": [condition]},
        ),
        "prediction",
    )
    service.tick()
    service._live_db.execute("PRAGMA busy_timeout=1")
    other = sqlite3.connect(db_path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    try:
        assert service.on_quote(quote(service, 97)).gate == "accepted"
    finally:
        other.execute("ROLLBACK")
        other.close()
    service.clock.advance(timedelta(seconds=1))  # type: ignore[attr-defined]
    service.on_quote(quote(service, 96))
    data = tools.call("get_forecast", {"forecast_id": "f1"}, actor="a").data
    assert data["thesis_status"] == "broken"


def test_a_channel_without_keys_is_said_out_loud(tools: MonitoringTools) -> None:
    arguments = {
        "name": "x",
        "instrument_id": STOCK,
        "trigger": LEVEL,
        "channels": ["in_app", "telegram"],
    }
    output = tools.call("create_alert", arguments, actor="chat")
    assert "telegram isn't set up yet" in output.summary
    with pytest.raises(MonitoringToolError, match="no channel named pager"):
        tools.call("create_alert", {**arguments, "channels": ["pager"]}, actor="chat")


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("place_order", {}),
        ("record_forecast", {}),
        ("create_alert", {"name": "x"}),
        ("get_forecast", {"forecast_id": "nope"}),
        ("delete_alert", {"alert_id": "nope"}),
        ("list_alerts", {"limit": 10_000}),
        ("list_alerts", {"extra": 1}),
        ("list_audit_log", {"before_seq": 10**30}),
        ("list_forecasts", {"before_seq": 10**30}),
        ("list_notifications", {"before_seq": 10**30}),
    ],
)
def test_bad_calls_get_a_plain_error(
    tools: MonitoringTools, name: str, arguments: dict[str, Any]
) -> None:
    with pytest.raises(MonitoringToolError):
        tools.call(name, arguments, actor="chat")


def test_reads_on_an_empty_store(tools: MonitoringTools) -> None:
    for tool in tools.all:
        if not tool.changes_state and tool.name != "get_forecast":
            assert tools.call(tool.name, {}, actor="chat").summary


def health(service: MonitoringService) -> dict[str, str]:
    report = asyncio.run(service.health.readiness())
    return {c.name: c.status for c in report.checks}


def test_health_says_when_prices_stop(service: MonitoringService, tools: MonitoringTools) -> None:
    clock = service.clock
    assert isinstance(clock, ManualClock)
    create(tools)
    service.tick()
    assert set(health(service).values()) >= {"ok"}
    assert health(service)["price_feed"] == "down", "watched, but no price has come"
    service.on_quote(quote(service, 100))
    assert health(service)["price_feed"] == "ok"
    clock.advance(timedelta(seconds=61))
    assert health(service)["price_feed"] == "down"
    clock.set(ist(HOLIDAY, 11))
    assert health(service)["price_feed"] == "ok", "no prices are expected on a holiday"


def test_an_app_on_sample_prices_has_no_real_feed_to_miss(
    service: MonitoringService, tools: MonitoringTools, clock: ManualClock
) -> None:
    create(tools)
    service.tick()
    service.on_quote(quote(service, 100, is_sample=True))
    assert health(service)["price_feed"] == "ok"
    clock.advance(timedelta(seconds=61))
    assert health(service)["price_feed"] == "down"


def test_the_list_says_when_only_sample_prices_fired_an_alert(
    service: MonitoringService, tools: MonitoringTools
) -> None:
    assert create(tools)["fired_on_sample"] is False
    service.tick()
    assert service.on_quote(quote(service, 1600, is_sample=True)).firings
    (alert,) = tools.call("list_alerts", {}, actor="a").data["alerts"]
    assert (alert["status"], alert["fired_on_sample"]) == ("active", True)


def test_an_alert_on_data_that_the_app_does_not_send_is_refused(service: MonitoringService) -> None:
    tools = MonitoringTools(service, not_fed={"daily_loss": "account results"})
    with pytest.raises(MonitoringToolError, match="no account results"):
        tools.call("create_alert", {"name": "x", "trigger": {"kind": "daily_loss"}}, actor="a")
    assert create(tools)["status"] == "active"


def test_an_alert_goes_to_every_channel_that_is_set_up_unless_it_names_some(
    db_path: Path, calendar: SessionCalendar, clock: ManualClock
) -> None:
    ready = NotifySettings.model_validate(
        {"telegram": {"enabled": True, "bot_token": "t", "chat_id": "1"}}
    )
    service = MonitoringService(
        db_path,
        calendar,
        FakeHistory(),
        clock=clock,
        channels=[TelegramChannel(ready.telegram), EmailChannel(ready.email)],
    )
    try:
        tools = MonitoringTools(service)
        assert create(tools)["channels"] == ["in_app", "telegram"]
        assert create(tools, channels=["in_app"])["channels"] == ["in_app"]
    finally:
        service.close()


def test_a_missing_holiday_list_shows_in_health(db_path: Path, clock: ManualClock) -> None:
    service = MonitoringService(db_path, SessionCalendar(), FakeHistory(), clock=clock)
    try:
        assert health(service)["price_feed"] == "degraded"
    finally:
        service.close()


def test_a_year_without_a_holiday_list_does_not_stop_the_app(
    db_path: Path, clock: ManualClock
) -> None:
    class NoList(SessionCalendar):
        def session(self, day: date) -> Session | None:
            raise CalendarError("no holiday list")

    service = MonitoringService(db_path, NoList(), FakeHistory(), clock=clock)
    try:
        service.tick()
        assert service.on_quote(quote(service, 100)).gate == "no_calendar"
        assert MonitoringTools(service).call("list_forecasts", {}, actor="a").summary
    finally:
        service.close()


def test_metrics_hold_no_symbols(service: MonitoringService, tools: MonitoringTools) -> None:
    create(tools)
    service.tick()
    service.on_quote(quote(service, 1600))
    service.on_event(event(service.clock))  # type: ignore[arg-type]
    text = service.metrics.render().decode()
    assert 'monitoring_alert_firings_total{kind="price_level"} 1.0' in text
    assert "RELIANCE" not in text


def test_a_stock_that_could_not_be_sold_is_scored_once_it_trades_again(
    db_path: Path, calendar: SessionCalendar, clock: ManualClock
) -> None:
    history = FakeHistory()
    service = MonitoringService(db_path, calendar, history, clock=clock)
    try:
        now = clock.now()
        service.record_forecast(
            forecast(
                made_at=now,
                data_as_of=now,
                base_day=DAY,
                reference_price="100",
                entry="next_open",
            ),
            "prediction",
        )
        # Locked at the lower limit for the target day and the five sessions after it.
        locked = {23: 90, 24: 81, 28: 73, 29: 66, 30: 59, 31: 53}
        bars = [bar(DAY, 99, 101, 98, 100)]
        bars += [bar(date(2026, 12, d), p, p, p, p) for d, p in locked.items()]
        history.put(*bars)
        clock.set(ist(date(2026, 12, 31), 16, 30))
        assert service.score_forecasts().unresolved == 1

        history.put(*bars, bar(date(2027, 1, 1), 50, 52, 48, 50))
        clock.set(ist(date(2027, 1, 1), 16, 30))
        service.score_forecasts()
        outcome = service.latest_outcome("f1")
        assert outcome is not None and outcome.measurement is not None
        assert outcome.measurement.actual_return == pytest.approx(50 / 90 - 1)
    finally:
        service.close()


def test_a_process_on_standby_checks_nothing_and_takes_over_what_was_saved(
    service: MonitoringService, db_path: Path, calendar: SessionCalendar, clock: ManualClock
) -> None:
    standby = MonitoringService(db_path, calendar, FakeHistory(), clock=clock, standby=True)
    create(MonitoringTools(standby), repeat="every")
    create(MonitoringTools(standby), name="Quiet", trigger={"kind": "stale_feed", "seconds": 60})
    service.tick()
    assert len(service.on_quote(quote(service, 1501)).firings) == 1
    assert standby.on_quote(quote(standby, 1501)).firings == ()
    clock.advance(timedelta(minutes=5))

    standby.take_over()
    assert standby.tick() == (), "the minutes before it took over are not an outage"
    assert standby.on_quote(quote(standby, 1502)).firings == (), "that move was told already"
    clock.advance(timedelta(seconds=5))
    standby.on_quote(quote(standby, 1400))
    clock.advance(timedelta(minutes=30))
    assert len(standby.on_quote(quote(standby, 1501)).firings) == 1
    assert len(standby.inbox._db.all("SELECT 1 FROM notifications")) == 2
    standby.close()
