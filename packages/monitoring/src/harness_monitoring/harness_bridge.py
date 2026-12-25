"""Joins the app: its tool registry, its calendar and its price store.

Import this only where the ``harness`` package is installed. Nothing else here needs it.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Callable, Collection, Iterable, Mapping
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from harness.calendar import CalendarGap, close_of, open_of
from harness.calendar import SessionCalendar as HarnessSessions
from harness.market import MarketDataProvider
from harness.tools import Effect, Health, Tool, ToolError, ToolInput, ToolResult
from pydantic import BaseModel, create_model

from .calendar import CalendarError, Session
from .clock import IST
from .ops.health import HealthStatus
from .service import MonitoringService
from .tools import MonitoringTool, MonitoringToolError, MonitoringTools
from .types import DailyBar, DailyHistory

_HEALTH: dict[HealthStatus, Health] = {
    "ok": Health.OK,
    "degraded": Health.DEGRADED,
    "down": Health.DOWN,
}


class MonitoringConnector:
    """Alerts, notifications, forecast results and the audit log as tools.

    A tool that changes something has the ``simulate`` effect, so the chat runs it only when the
    person asked for it in the same turn.
    """

    name = "monitoring"
    title = "Alerts and forecast tracking"

    def __init__(
        self,
        service: MonitoringService,
        *,
        actor: str | Callable[[], str] = "app",
        not_fed: Mapping[str, str] | None = None,
        hidden: Callable[[], Collection[str]] = tuple,
        closes_only: bool = False,
    ) -> None:
        """``actor`` goes in the audit log. For the others see ``MonitoringTools``."""
        self._service = service
        self._tools = MonitoringTools(
            service, not_fed=not_fed, hidden=hidden, closes_only=closes_only
        )
        self._actor = actor

    def tools(self) -> Iterable[Tool]:
        return [self._tool(tool) for tool in self._tools.all]

    def _tool(self, tool: MonitoringTool) -> Tool:
        async def run(arguments: BaseModel) -> ToolResult:
            # Only what was given, so that the tool can tell a choice from a default.
            given = {k: v for k, v in arguments if k in arguments.model_fields_set}
            parsed = tool.input_model.model_validate(given)
            actor = self._actor if isinstance(self._actor, str) else self._actor()
            try:
                output = await asyncio.to_thread(self._tools.run, tool, parsed, actor=actor)
            except MonitoringToolError as error:
                raise ToolError(str(error)) from error
            return ToolResult(
                summary=output.summary,
                data=output.data,
                source="harness-monitoring",
                as_of=datetime.now(UTC).isoformat(),
                synthetic=output.is_sample,
            )

        # The registry wants its own base class; the fields and checks stay those of the tool.
        model: Any = create_model(tool.input_model.__name__, __base__=(tool.input_model, ToolInput))
        effect = Effect.SIMULATE if tool.changes_state else Effect.READ
        # With the core installed, mypy sees what create_model returns and not ToolInput.
        return Tool(tool.name, tool.description, model, run, effect)  # type: ignore[arg-type,unused-ignore]

    async def status(self) -> tuple[Health, str]:
        report = await self._service.health.readiness()
        problems = [c.detail for c in report.checks if c.status != "ok" and c.detail]
        return _HEALTH[report.status], " ".join(problems) or "Alerts are running."


class HarnessCalendar:
    """The app's calendar for this package. A year with no holiday list is an error."""

    def __init__(self, sessions: HarnessSessions) -> None:
        self._sessions = sessions

    def local_date(self, at: datetime) -> date:
        return at.astimezone(IST).date()

    def covers(self, day: date) -> bool:
        return bool(self._sessions.covers(day.year))

    def session(self, day: date) -> Session | None:
        try:
            if not self._sessions.is_session(day):
                return None
            return Session(day, open_of(day), close_of(day))  # special sessions have other hours
        except CalendarGap as error:
            raise CalendarError(str(error)) from error

    def add_sessions(self, day: date, count: int) -> date:
        if count < 1:
            raise CalendarError("count must be at least 1")
        try:
            for _ in range(count):
                day = self._sessions.next_session(day)
        except CalendarGap as error:
            raise CalendarError(str(error)) from error
        return day

    def sessions_between(self, start: date, end: date) -> int:
        try:
            return int(self._sessions.session_count(start + timedelta(days=1), end))
        except CalendarGap as error:
            raise CalendarError(str(error)) from error


class ProviderHistory:
    """Daily bars, splits and bonuses from the app's market data provider."""

    def __init__(self, provider: MarketDataProvider) -> None:
        self._provider = provider

    def share_ratio(self, instrument_id: str, after: date, through: date) -> Decimal | None:
        exchange, _, symbol = instrument_id.partition(":")
        # Unadjusted prices mean that no actions are loaded, which isn't the same as none.
        if exchange != "NSE" or not self._provider.meta().adjusted:
            return None
        actions = self._provider.share_actions([symbol], after + timedelta(days=1), through)
        return math.prod((Decimal(str(a.ratio)) for a in actions), start=Decimal(1))

    def daily(self, instrument_id: str, start: date, end: date) -> DailyHistory:
        exchange, _, symbol = instrument_id.partition(":")
        if exchange != "NSE":
            # The provider's symbols are NSE's, and another exchange's price is no stand-in.
            sample = self._provider.synthetic
            return DailyHistory((), self._provider.name, adjusted=True, is_sample=sample)
        bars, meta = self._provider.bars(symbol, start, end)
        return DailyHistory(
            bars=tuple(
                DailyBar(b.date, *(Decimal(str(p)) for p in (b.open, b.high, b.low, b.close)))
                for b in bars
                if b.volume != 0  # No trade: its prices are not ones anybody could get.
            ),
            source=meta.source,
            adjusted=meta.adjusted,
            is_sample=meta.synthetic,
        )
