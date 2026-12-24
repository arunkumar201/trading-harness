"""The three uses of an AI model that cost money, and the settings that cap each of them."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from harness_api.integrations.spec import EnvValue, IntegrationSettings

Feature = Literal["chat", "research", "committee"]

SWITCHES: dict[Feature, str] = {
    "chat": "ai_chat",
    "research": "ai_research",
    "committee": "research_committee",
}
"""The integration that turns each one on and holds its caps."""

GEMINI = "GEMINI_API_KEY"
DATA_TERMS = (
    "Questions and market data go to Google's Gemini API, under its terms. No names, e-mail "
    "addresses or account numbers are sent. Use a paid key: Google may use what a free key sends."
)


def gemini_key(*, required: bool = True) -> EnvValue:
    return EnvValue(GEMINI, "Gemini key", required=required)


class SpendingSettings(IntegrationSettings):
    daily_usd_per_person: float = Field(
        default=2, ge=0, le=10_000, title="Most US dollars a day for one person"
    )
    monthly_usd: float = Field(
        default=50, ge=0, le=1_000_000, title="Most US dollars a month for one organisation"
    )
