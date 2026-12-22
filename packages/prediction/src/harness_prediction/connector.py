"""Joins the app's ``ToolRegistry`` from ``packages/harness``, so the chat can use predictions.

Import this module only where the ``harness`` package is installed. The rest of this package
does not need it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

from harness.tools import Health, Tool, ToolError, ToolInput
from harness.tools import ToolResult as AppToolResult
from pydantic import BaseModel, create_model

from .registry import ModelRegistry
from .store import ForecastStore
from .tools import SAMPLE_WARNING, PredictionTools
from .types import DataKind, ModelStatus


def _percent(value: float) -> str:
    return f"{value:.1%}"


def _summary(name: str, data: dict[str, Any]) -> str:
    """One or two plain sentences built from the figures, with no opinion added."""
    if name == "get_stock_forecast":
        return " ".join(
            f"{f['instrument_id']} over {f['spec']['horizon']} sessions: expected return "
            f"{_percent(f['expected_return'])} before costs of {_percent(f['round_trip_cost'])}, "
            f"{_percent(f['prob_positive'])} chance of a gain."
            for f in data["forecasts"]
        )
    if name == "get_stock_rankings":
        return str(data["note"])
    if name == "get_forecast_history":
        return f"{data['count']} saved forecasts, {data['live_count']} of them made live."
    if name == "list_prediction_models":
        return f"{data['count']} saved prediction models."
    model = data["model"]
    passed = sum(c["passed"] for c in model["checks"])
    return (
        f"{model['model_id']} is {model['status']}: "
        f"{passed} of {len(model['checks'])} release checks passed."
    )


def _as_of(data: dict[str, Any]) -> str | None:
    forecasts = data.get("forecasts") or [{}]
    value = data.get("as_of_session") or forecasts[0].get("as_of_session")
    return None if value is None else str(value)


class PredictionConnector:
    """Forecasts and rankings as read-only tools. ``data_kind`` sets what is read by default."""

    name = "prediction"
    title = "Stock predictions"

    def __init__(
        self,
        store: ForecastStore,
        registry: ModelRegistry,
        *,
        data_kind: DataKind = DataKind.REAL,
    ) -> None:
        self._registry = registry
        self._tools = PredictionTools(store, registry)
        self._kind = data_kind

    def _handler(self, name: str) -> Callable[[BaseModel], Awaitable[AppToolResult]]:
        async def run(arguments: BaseModel) -> AppToolResult:
            given = arguments.model_dump(exclude_unset=True)
            if "data_kind" in type(arguments).model_fields:
                given.setdefault("data_kind", self._kind.value)
            # Reads touch the disk, so keep them off the event loop.
            result = await asyncio.to_thread(self._tools.call, name, given)
            if not result.ok or result.data is None:
                raise ToolError(result.error.message if result.error else "The tool failed.")
            text = _summary(name, result.data)
            if result.warning:
                text = f"{result.warning} {text}"
            return AppToolResult(
                summary=text,
                data=result.data,
                source="harness-prediction",
                as_of=_as_of(result.data),
                synthetic=SAMPLE_WARNING in (result.warning or ""),
            )

        return run

    def _input(self, name: str) -> type[ToolInput]:
        """The tool's argument model, as the kind of model the app's registry asks for."""
        model = self._tools.input_model(name)
        made: Any = create_model(model.__name__, __base__=(model, ToolInput))
        return made  # type: ignore[no-any-return, unused-ignore]

    def tools(self) -> Iterable[Tool]:
        return [
            Tool(spec.name, spec.description, self._input(spec.name), self._handler(spec.name))
            for spec in self._tools.specs()
        ]

    async def status(self) -> tuple[Health, str]:
        cards = await asyncio.to_thread(self._registry.list, data_kind=self._kind)
        if not cards:
            return Health.NOT_CONFIGURED, "No prediction model has been trained yet."
        if not any(card.status is ModelStatus.APPROVED for card in cards):
            return Health.DEGRADED, "No prediction model has passed its release checks yet."
        return Health.OK, f"{len(cards)} prediction models are saved."
