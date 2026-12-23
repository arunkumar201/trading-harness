"""The exposure table: which stocks a factor bears on, and where each row comes from."""

from __future__ import annotations

from collections import Counter
from datetime import date
from functools import cache
from importlib.resources import files
from typing import Literal

import yaml  # type: ignore[import-untyped]  # no stubs, and the rows are validated below
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

Factor = Literal["crude_oil", "usd_inr", "us_rates", "monsoon", "steel", "gold"]
Direction = Literal[-1, 0, 1]
Strength = Literal["low", "medium", "high"]
MARKET = "market"


class Exposure(BaseModel):
    """One row. ``direction`` is the effect on the stock when the factor goes up."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    factor: Factor
    stock: str | None = None
    sector: str | None = None  # "market" means every stock
    direction: Direction
    strength: Strength
    reason: str = Field(min_length=1)
    source: str = Field(pattern=r"^https://\S+$")
    checked_on: date

    @model_validator(mode="after")
    def _one_target(self) -> Exposure:
        if bool(self.stock) == bool(self.sector):
            raise ValueError(f"row {self.id}: give a stock or a sector, not both or neither")
        return self


_ROWS = TypeAdapter(list[Exposure])


@cache
def _shipped() -> str:
    return (files("harness_research") / "data" / "exposures.yaml").read_text(encoding="utf-8")


def load_exposures(text: str | None = None) -> list[Exposure]:
    """The rows in ``text``, or the shipped table. Raises ``ValueError`` on a bad row."""
    rows = _ROWS.validate_python(yaml.safe_load(_shipped() if text is None else text))
    if repeated := [key for key, count in Counter(row.id for row in rows).items() if count > 1]:
        raise ValueError(f"row ids used twice: {', '.join(repeated)}")
    return rows
