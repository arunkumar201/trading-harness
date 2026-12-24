"""The research agents. Without a key they list facts and analyse nothing."""

from __future__ import annotations

from typing import TYPE_CHECKING

from harness.tools import Connector

from harness_api.ai.caps import DATA_TERMS, gemini_key
from harness_api.ai.settings import ResearchSettings
from harness_api.integrations.spec import IntegrationSpec

if TYPE_CHECKING:
    from harness_api.services import Services


async def _connect(services: Services, chosen: ResearchSettings) -> Connector:
    return services.research.start


SPEC = IntegrationSpec(
    id="ai_research",
    title="AI research",
    summary="Seven researchers study one stock side by side and a reviewer argues against them.",
    category="research",
    licence=f"LangGraph runs it (MIT). Ideas from TradingAgents, no code. {DATA_TERMS}",
    adds=(
        "Research on a stock, started in Research, on a stock's page or in the chat",
        "A live timeline of each researcher's work",
        "Reports whose claims link to their sources. Finished ones stay readable",
        "Without a Gemini key: reports that list facts and analyse nothing, at no cost",
    ),
    settings=ResearchSettings,
    env=(gemini_key(required=False),),
    setup="It works without a key. For analysis, put GEMINI_API_KEY in .env and restart this app.",
    # It was there for everybody before it had a switch, and costs nothing without a key.
    on_by_default=lambda env: True,
    connect=_connect,
)
