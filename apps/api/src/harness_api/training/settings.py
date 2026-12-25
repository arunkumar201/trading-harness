"""What an admin may set for the training. Light, because every process reads the catalogue."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date
from typing import Literal

from pydantic import Field, field_validator

from harness_api.integrations.spec import IntegrationSettings

LIGHTGBM = "lightgbm"
QLIB = "qlib"
MLFLOW = "mlflow"
_MOVE = re.compile(r"([A-Z0-9&_-]{1,32}) (\d{4}-\d{2}-\d{2})")


def read_moves(texts: Iterable[str]) -> frozenset[tuple[str, date]]:
    """``TCS 2024-03-01`` means that this stock's large move into that day was real."""
    found = set()
    for text in texts:
        match = _MOVE.fullmatch(text.strip().upper())
        if match is None:
            raise ValueError(f"write a symbol and a date, like TCS 2024-03-01, not {text}")
        found.add((f"NSE:{match[1]}", date.fromisoformat(match[2])))
    return frozenset(found)


class LightGbmIntegration(IntegrationSettings):
    most_stocks: int = Field(
        default=200, ge=20, le=2000, title="Most traded stocks that a new model looks at"
    )
    years: int = Field(default=5, ge=2, le=15, title="Years of prices to train on, at most")
    hours: float = Field(default=4, ge=0.1, le=24, title="Hours before a training is stopped")
    memory_mb: int = Field(
        default=6144, ge=1024, le=131072, title="Memory a training may use, in MB"
    )
    retrain: Literal["never", "monthly"] = Field(
        default="never", title="Train new candidates by itself. They are never promoted by itself"
    )
    real_moves: list[str] = Field(
        default=[],
        max_length=200,
        title="Overnight moves of 40% or more that you checked are real, such as TCS 2024-03-01",
    )

    @field_validator("real_moves")
    @classmethod
    def _readable(cls, value: list[str]) -> list[str]:
        read_moves(value)
        return value


class MlflowIntegration(IntegrationSettings):
    experiment: str = Field(
        default="forecast-models",
        pattern=r"^[A-Za-z0-9 _-]{1,64}$",
        title="Name of the MLflow experiment that holds the runs",
    )
    timeout_seconds: float = Field(default=5, gt=0, le=60, title="Seconds to wait for an answer")
