"""What an admin sets for the factor lab."""

from __future__ import annotations

from pydantic import Field

from harness_api.integrations.spec import IntegrationSettings

ID = "vibe_factors"
KIND = "factor_test"
"""Of the job that does a test."""


class FactorSettings(IntegrationSettings):
    max_stocks: int = Field(default=500, ge=5, le=5000, title="Most stocks in one test")
    max_years: int = Field(default=5, ge=1, le=20, title="Most years of prices in one test")
    runs_at_once: int = Field(default=3, ge=1, le=20, title="Tests at once for one person")
    runs_per_day: int = Field(default=50, ge=1, le=1000, title="Tests a day for one person")
