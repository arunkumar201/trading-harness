"""What an admin sets for research. No AI library here: every process loads this."""

from __future__ import annotations

from pydantic import Field

from harness_api.ai.caps import SpendingSettings


class ResearchSettings(SpendingSettings):
    max_cost_usd: float = Field(
        default=0.25, gt=0, le=20, title="Most US dollars for one standard run"
    )
    runs_per_day: int = Field(default=20, ge=1, le=1000, title="Runs a day for one person")
    runs_at_once: int = Field(default=3, ge=1, le=50, title="Runs at once for one person")
    runs_at_once_all: int = Field(
        default=12, ge=1, le=500, title="Runs at once for one organisation"
    )


class CommitteeSettings(SpendingSettings):
    max_cost_usd: float = Field(
        default=0.6, gt=0, le=50, title="Most US dollars for one committee run"
    )
    runs_per_day: int = Field(
        default=5, ge=1, le=1000, title="Runs a day for one person, standard ones counted too"
    )
    rounds: int = Field(default=1, ge=1, le=2, title="Rounds of the debate, 1 or 2")
