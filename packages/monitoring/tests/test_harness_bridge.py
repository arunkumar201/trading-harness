"""Runs only in the full workspace, where the app's core package is installed."""

from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path

import pytest

from conftest import HOLIDAY, ist
from harness_monitoring.calendar import CalendarError
from harness_monitoring.clock import ManualClock
from harness_monitoring.service import MonitoringService

pytest.importorskip("harness")

from harness.calendar import SessionCalendar as HarnessSessions
from harness.market import ShareAction, SyntheticProvider
from harness.tools import Effect, Health, ToolError, ToolRegistry
from harness.tools.testing import assert_tool_contract

from harness_monitoring.forecasts.models import ForecastRecord
from harness_monitoring.harness_bridge import (
    HarnessCalendar,
    MonitoringConnector,
    ProviderHistory,
)


def test_the_connector_works_in_the_app_registry(db_path: Path, clock: ManualClock) -> None:
    calendar = HarnessCalendar(HarnessSessions({2026: frozenset({HOLIDAY})}))
    provider = SyntheticProvider()
    service = MonitoringService(db_path, calendar, ProviderHistory(provider), clock=clock)
    registry = ToolRegistry([MonitoringConnector(service, actor="arun")])
    trigger = {"kind": "price_level", "side": "above", "level": "100"}

    async def scenario() -> None:
        made = await registry.run(
            "create_alert", {"name": "x", "instrument_id": "NSE:TCS", "trigger": trigger}
        )
        assert made.data["alert"]["status"] == "active"
        listed = await registry.run("list_alerts", {})
        assert len(listed.data["alerts"]) == 1
        with pytest.raises(ToolError):
            await registry.run("delete_alert", {"alert_id": "nope"})
        service.tick()
        (status,) = await registry.statuses()
        assert status.health is Health.DEGRADED, "no price has come yet"

    asyncio.run(scenario())
    assert registry.get("create_alert").effect is Effect.SIMULATE
    assert registry.get("get_forecast_scorecard").effect is Effect.READ
    service.close()


def test_every_tool_keeps_the_contract(db_path: Path, clock: ManualClock) -> None:
    calendar = HarnessCalendar(HarnessSessions({2026: frozenset({HOLIDAY})}))
    history = ProviderHistory(SyntheticProvider())
    service = MonitoringService(db_path, calendar, history, clock=clock)
    tools = {tool.name: tool for tool in MonitoringConnector(service).tools()}
    now = clock.now()
    service.record_forecast(
        ForecastRecord.model_validate(
            {
                "forecast_id": "f1",
                "instrument_id": "NSE:TCS",
                "model_version": "m1",
                "made_at": now,
                "data_as_of": now,
                "base_day": calendar.local_date(now),
                "horizon_sessions": 1,
                "reference_price": "100",
                "direction": "bullish",
                "probability": 0.6,
                "decision": "accepted",
                "cost_bps": 0,
                "thesis": {"summary": "s"},
                "is_sample": False,
            }
        ),
        "test",
    )

    async def scenario() -> None:
        trigger = {"kind": "price_level", "side": "above", "level": "100"}
        made = await assert_tool_contract(
            tools["create_alert"], {"name": "x", "instrument_id": "NSE:TCS", "trigger": trigger}
        )
        alert = {"alert_id": made.data["alert"]["id"]}
        calls: dict[str, dict[str, object]] = {
            "list_alerts": {},
            "set_alert_enabled": {**alert, "enabled": False},
            "delete_alert": alert,
            "list_notifications": {},
            "mark_notifications_read": {"notification_ids": ["n1"]},
            "list_forecasts": {},
            "get_forecast": {"forecast_id": "f1"},
            "get_forecast_scorecard": {},
            "list_model_states": {},
            "list_audit_log": {},
        }
        assert {"create_alert", *calls} == set(tools)
        for name, arguments in calls.items():
            await assert_tool_contract(tools[name], arguments)

    asyncio.run(scenario())
    service.close()


def test_the_app_calendar() -> None:
    calendar = HarnessCalendar(HarnessSessions({2026: frozenset({HOLIDAY})}))
    assert calendar.session(HOLIDAY) is None
    session = calendar.session(date(2026, 12, 24))
    assert session is not None and session.open == ist(date(2026, 12, 24), 9, 15)
    assert calendar.add_sessions(date(2026, 12, 24), 1) == date(2026, 12, 28)
    assert calendar.sessions_between(date(2026, 12, 24), date(2026, 12, 28)) == 1
    with pytest.raises(CalendarError):
        calendar.session(date(2028, 1, 3))


def test_the_app_calendar_has_the_special_sessions() -> None:
    calendar = HarnessCalendar(HarnessSessions())
    budget, muhurat = date(2026, 2, 1), date(2026, 11, 8)
    full, short = calendar.session(budget), calendar.session(muhurat)
    assert full is not None and short is not None
    assert (full.open, full.close) == (ist(budget, 9, 15), ist(budget, 15, 30))
    assert (short.open, short.close) == (ist(muhurat, 14, 20), ist(muhurat, 15, 30))
    assert calendar.add_sessions(date(2026, 11, 6), 1) == muhurat
    assert calendar.sessions_between(date(2026, 1, 30), date(2026, 2, 2)) == 2


def test_sample_prices_stay_marked() -> None:
    provider = SyntheticProvider()
    symbol = provider.instruments()[0].symbol
    bars, _ = provider.bars(symbol)
    history = ProviderHistory(provider).daily(f"NSE:{symbol}", bars[-3].date, bars[-1].date)
    assert len(history.bars) == 3 and history.is_sample


def test_a_bse_forecast_is_not_scored_on_nse_prices() -> None:
    provider = SyntheticProvider()
    symbol = provider.instruments()[0].symbol
    bars, _ = provider.bars(symbol)
    history = ProviderHistory(provider).daily(f"BSE:{symbol}", bars[-3].date, bars[-1].date)
    assert history.bars == () and history.is_sample


def test_a_session_without_a_trade_has_no_price() -> None:
    class Suspended(SyntheticProvider):
        def bars(self, symbol: str, start: date | None = None, end: date | None = None):  # type: ignore[no-untyped-def]
            bars, meta = super().bars(symbol, start, end)
            bars[-2] = bars[-2].model_copy(update={"volume": 0})
            return bars, meta

    provider = Suspended()
    symbol = provider.instruments()[0].symbol
    bars, _ = provider.bars(symbol)
    history = ProviderHistory(provider).daily(f"NSE:{symbol}", bars[-3].date, bars[-1].date)
    assert [b.day for b in history.bars] == [bars[-3].date, bars[-1].date]


def test_shares_from_splits_and_bonuses_come_from_the_provider() -> None:
    class WithActions(SyntheticProvider):
        def share_actions(self, symbols: list[str], start: date, end: date) -> list[ShareAction]:
            actions = [
                ShareAction(symbol=symbols[0], ex_date=date(2026, 12, 22), ratio=2.0),
                ShareAction(symbol=symbols[0], ex_date=date(2026, 12, 24), ratio=1.25),
            ]
            return [a for a in actions if start <= a.ex_date <= end]

    history = ProviderHistory(WithActions())
    # An action on the first day is already in the price of that day.
    assert history.share_ratio("NSE:TCS", date(2026, 12, 22), date(2026, 12, 24)) == 1.25
    assert history.share_ratio("NSE:TCS", date(2026, 12, 21), date(2026, 12, 24)) == 2.5
    assert history.share_ratio("BSE:TCS", date(2026, 12, 21), date(2026, 12, 24)) is None
