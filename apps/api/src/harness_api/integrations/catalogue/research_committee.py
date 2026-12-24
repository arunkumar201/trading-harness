"""A debate and a risk review on top of AI research. The idea is from TradingAgents."""

from __future__ import annotations

from typing import TYPE_CHECKING

from harness.tools import Health

from harness_api.ai.caps import DATA_TERMS, gemini_key
from harness_api.ai.settings import CommitteeSettings
from harness_api.integrations.spec import IntegrationSpec

if TYPE_CHECKING:
    from harness_api.services import Services


async def _check(services: Services, chosen: CommitteeSettings) -> tuple[Health, str]:
    from harness_api.ai.probe import ask_model

    return await ask_model(services, "committee")


SPEC = IntegrationSpec(
    id="research_committee",
    title="Research committee",
    summary="A bull and a bear argue over the checked claims, then a risk review weighs them.",
    category="research",
    licence="The roles come from TradingAgents (Apache-2.0), in our own words and code. "
    f"{DATA_TERMS}",
    adds=(
        "The choice Committee when research is started. It needs AI research on as well",
        "Both sides of the case, what they could not settle and what would change the view",
        "The verdict says which way the evidence leans, never buy or sell",
    ),
    settings=CommitteeSettings,
    env=(gemini_key(),),
    setup="Put the key in .env as GEMINI_API_KEY and restart this app.",
    check=_check,
)
