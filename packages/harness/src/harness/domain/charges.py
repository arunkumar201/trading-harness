"""A trade to be charged, what it cost, and where a rate comes from."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from harness.domain.ids import InstrumentId
from harness.domain.money import Money, Price, Quantity

Side = Literal["BUY", "SELL"]
_NONE = Money("0")


@dataclass(frozen=True, slots=True)
class Source:
    url: str
    confirmed: bool = True
    checked_on: date = date(2026, 12, 22)


class ChargeableTrade(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    day: date
    """The trading day, which decides which rates apply."""
    instrument_id: InstrumentId
    side: Side
    quantity: Quantity
    price: Price


class ChargeBreakdown(BaseModel):
    """What one trade cost, item by item, in the currency of its market.

    Each market names its own items. The Indian ones are those of ``harness.charges.Charges``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    items: dict[str, Money] = Field(default_factory=dict)

    @property
    def total(self) -> Money:
        return sum(self.items.values(), _NONE)

    @property
    def dp(self) -> Money:
        """The Indian depository charge, which a day's first sale of a stock pays."""
        return self.items.get("dp", _NONE)

    def __add__(self, other: ChargeBreakdown) -> ChargeBreakdown:
        names = self.items | other.items
        return ChargeBreakdown(
            items={n: self.items.get(n, _NONE) + other.items.get(n, _NONE) for n in names}
        )


__all__ = ["ChargeBreakdown", "ChargeableTrade", "Side", "Source"]
