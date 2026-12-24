"""The level of a market index, day by day. For who is in an index see ``indices``.

An index is a number, so it can be charted and watched but never bought: its symbol starts with
``INDEX:`` and the paper account refuses that. Real levels need a licence from the index owner, so
the only one here is made up. ``model_dump_json`` and ``model_validate_json`` store and read one.
"""

from __future__ import annotations

from datetime import date, datetime
from itertools import pairwise
from typing import Self, cast

import pandas as pd
from harness.domain import UtcTime
from harness.market import INDEX, MarketDataProvider
from harness.markets import get_market
from pydantic import BaseModel, ConfigDict, Field, model_validator


class IndexLevel(BaseModel):
    """One session of an index, in points."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    date: date
    open: float = Field(gt=0)
    high: float = Field(gt=0)
    low: float = Field(gt=0)
    close: float = Field(gt=0)
    available_at: UtcTime
    """When the level was first public."""

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if not self.low <= min(self.open, self.close) <= max(self.open, self.close) <= self.high:
            raise ValueError(f"The levels of {self.date} don't fit between its low and high.")
        return self


class MarketIndex(BaseModel):
    """An index and its daily levels, oldest first."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: str = Field(pattern=rf"^{INDEX}[A-Z0-9&_-]{{1,26}}$")
    name: str = Field(min_length=1)
    source: str = Field(min_length=1)
    synthetic: bool
    levels: tuple[IndexLevel, ...]

    @model_validator(mode="after")
    def _honest(self) -> Self:
        called = self.symbol.removeprefix(INDEX).startswith("SAMPLE"), self.name[:7] == "Sample "
        if self.synthetic and not all(called):
            raise ValueError("Made-up levels must be called Sample, never by a real index's name.")
        if any(first.date >= second.date for first, second in pairwise(self.levels)):
            raise ValueError("Levels must be in order, with one a day.")
        return self


def sample_index(provider: MarketDataProvider) -> MarketIndex:
    """The average price of the made-up stocks. An average of prices, not of moves, needs no first
    day, so a past level stays the same when a session is added."""
    if not provider.synthetic:
        raise ValueError("A sample index is only for sample prices.")
    panel = provider.panel([i.symbol for i in provider.instruments()])
    means = pd.DataFrame({f: panel[f].mean(axis=1) for f in ("open", "high", "low", "close")})
    market = get_market("NSE")
    days = cast("pd.DatetimeIndex", means.index).date
    return MarketIndex(
        symbol=f"{INDEX}SAMPLE",
        name="Sample Market Index",
        source="Average price of the sample stocks",
        synthetic=True,
        levels=tuple(
            IndexLevel(
                date=day,
                open=o,
                high=h,
                low=lo,
                close=c,
                available_at=datetime.combine(day, market.closes, market.time_zone),
            )
            for day, (o, h, lo, c) in zip(days, means.round(2).to_numpy().tolist(), strict=True)
        ),
    )
