from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from alert_support import DAY, STOCK, event
from conftest import HOLIDAY, ist
from harness_monitoring.calendar import CalendarError, Session, SessionCalendar
from harness_monitoring.clock import ManualClock
from harness_monitoring.notify.settings import NotifySettings
from harness_monitoring.notify.telegram import TelegramChannel
from harness_monitoring.service import MonitoringService
from harness_monitoring.tools import MonitoringToolError, MonitoringTools
from harness_monitoring.types import Quote
from test_forecast_ledger import forecast
from test_forecast_outcomes import FakeHistory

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
