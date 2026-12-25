"""Live analysis: the technical reading of every stock, with rules from Daily Stock Analysis."""

from __future__ import annotations

from typing import TYPE_CHECKING

from harness.tools import Health
from pydantic import Field

from harness_api.integrations.spec import IntegrationSettings, IntegrationSpec

if TYPE_CHECKING:
    from fastapi import APIRouter
    from harness_analysis import AnalysisConnector

    from harness_api.services import Services

ID = "live_analysis"


class LiveAnalysisSettings(IntegrationSettings):
    stale_after_seconds: float = Field(
        default=15, ge=5, le=600, title="Seconds without a price before a reading counts as old"
    )
    surge_ratio: float = Field(
        default=2, ge=1.2, le=20, title="Times the usual volume that counts as unusual"
    )


async def _connect(services: Services, chosen: LiveAnalysisSettings) -> AnalysisConnector:
    from harness_api.live_analysis.connector import SwitchedAnalysis

    engine = services.analysis.engine
    engine.stale_after = chosen.stale_after_seconds
    engine.surge_ratio = chosen.surge_ratio
    services.analysis.switch(True)
    return SwitchedAnalysis(services.analysis)


async def _check(services: Services, chosen: LiveAnalysisSettings) -> tuple[Health, str]:
    from harness_analysis import AnalysisConnector

    return await AnalysisConnector(services.analysis).status()


def _router() -> APIRouter:
    from harness_api.live_analysis.routes import router

    return router()


SPEC = IntegrationSpec(
    id=ID,
    title="Live analysis",
    summary="A technical reading of every stock from its prices, by fixed rules and without AI.",
    category="signals",
    licence="MIT. Two files and the scoring rules come from Daily Stock Analysis by ZhuLinsen; the "
    "notice is in vendor/daily-stock-analysis. The readings follow the terms of the prices in use.",
    adds=(
        "The Technical scan in the Integrations panel: every stock by its score",
        "The technical reading of the selected stock in the AI view",
        "Three chat tools, /analyze and /scan. The newest price stays",
        "Notes of changes, such as a new 20-day high",
    ),
    settings=LiveAnalysisSettings,
    processes=("api",),
    # It ran before there was a switch for it, so it stays on until an admin turns it off.
    on_by_default=lambda env: True,
    connect=_connect,
    check=_check,
    router=_router,
    viewer_tools=("get_live_analysis", "scan_live_analysis", "get_analysis_events"),
)
