"""The tools that researchers use, as the app offers them: real ones, and a stand-in forecast."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from typing import Any

from harness.connectors import MarketConnector, ResearchConnector
from harness.market import SyntheticProvider
from harness.tools import Health, Tool, ToolInput, ToolRegistry, ToolResult

UNPROVEN: dict[str, Any] = {
    "horizon": 5,
    "as_of": "2026-12-18",
    "late": False,
    "probability": 0.573,
    "expected_return": 0.0124,
    "round_trip_cost": 0.003,
    "model": "m1",
    "model_stage": "shadow",
    "track_record_long_enough": False,
    "track_record": "The track record is too short to judge it: 1 of its 3 finished forecasts were "
    "right, and it takes 250.",
}
PROVEN = UNPROVEN | {
    "model": "m2",
    "model_stage": "active",
    "track_record_long_enough": True,
    "track_record": "Track record: 160 of its 300 finished forecasts were right (53.3%), on 60 "
    "different days.",
}


class ForecastInput(ToolInput):
    symbol: str


class Forecasts:
    """Answers as the app's ``get_stock_forecast`` does. The app's own test checks that it fits."""

    name = "forecasts"
    title = "Forecasts"

    def __init__(
        self,
        *forecasts: dict[str, Any],
        without: Iterable[dict[str, Any]] = (),
        held_back: Iterable[dict[str, Any]] = (),
    ) -> None:
        self._forecasts = list(forecasts)
        self._held_back = list(held_back)
        self._without = list(without)

    def tools(self) -> list[Tool]:
        return [Tool("get_stock_forecast", "The saved forecast.", ForecastInput, self._answer)]

    async def status(self) -> tuple[Health, str]:
        return Health.OK, "Ready."

    async def _answer(self, asked: ForecastInput) -> ToolResult:
        said = self._forecasts or self._without
        return ToolResult(
            summary="57.3% chance of a gain",
            data={
                "symbol": asked.symbol,
                "forecasts": self._forecasts,
                "held_back": self._held_back,
                "without": self._without,
                "why_none": None if said else "No forecast model is in use yet.",
            },
            source="Saved forecasts",
            as_of="2026-12-18" if said else None,
            synthetic=True,
        )


def app_tools(
    provider: SyntheticProvider | None = None, forecasts: Forecasts | None = None
) -> ToolRegistry:
    provider = provider or SyntheticProvider(end=date(2026, 12, 18))
    return ToolRegistry(
        [
            MarketConnector(provider),
            ResearchConnector(provider),
            forecasts or Forecasts(UNPROVEN),
        ]
    )
