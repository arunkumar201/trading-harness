"""How the forecasts are doing, for the Integrations screen. It has no tools."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable

from harness.market import MarketDataProvider
from harness.tools import Health, Tool, ToolError

from harness_api.forecasts import Models, Stage


class ModelsConnector:
    name = "models"
    title = "Forecast models"

    def __init__(self, models: Models, provider: MarketDataProvider) -> None:
        self._models = models
        self._provider = provider

    def tools(self) -> Iterable[Tool]:
        return ()

    async def status(self) -> tuple[Health, str]:
        try:
            meta = await asyncio.to_thread(self._provider.meta)
        except ToolError as error:
            return Health.NOT_CONFIGURED, str(error)
        if self._provider.synthetic:
            return Health.OK, "Made-up prices, so every model is a sample."
        if not meta.adjusted:
            return Health.NOT_CONFIGURED, "No splits and bonuses are loaded, so nothing can train."
        active = [m for m in await self._models.list([Stage.ACTIVE]) if not m.is_sample]
        if not active:
            return Health.DEGRADED, "No model has passed every check and been promoted yet."
        horizons = ", ".join(str(m.horizon) for m in sorted(active, key=lambda m: m.horizon))
        return Health.OK, f"A model is in use for {horizons} sessions."
