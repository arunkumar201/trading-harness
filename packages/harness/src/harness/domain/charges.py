"""A trade to be charged, what it cost, and where a rate comes from."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from harness.domain.ids import InstrumentId
from harness.domain.money import RUPEES, Money, Price, Quantity

Side = Literal["BUY", "SELL"]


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

    @model_validator(mode="after")
    def _of_one_currency(self) -> Self:
        if len(found := {part.currency for part in self.items.values()}) > 1:
            raise ValueError(f"the charges of a trade are in one currency, not {sorted(found)}")
        return self

    @property
    def currency(self) -> str:
        return next((part.currency for part in self.items.values()), RUPEES)

    @property
    def total(self) -> Money:
        return sum(self.items.values(), Money(0, self.currency))

    @property
    def dp(self) -> Money:
        """The Indian depository charge, which a day's first sale of a stock pays."""
        return self.items.get("dp", Money(0, self.currency))

    def __add__(self, other: ChargeBreakdown) -> ChargeBreakdown:
        if self.items and other.items:
            _ = self.total + other.total  # refused here also when they have no item in common
        items = dict(self.items)
        for name, part in other.items.items():
            items[name] = items[name] + part if name in items else part
        return ChargeBreakdown(items=items)


__all__ = ["ChargeBreakdown", "ChargeableTrade", "Side", "Source"]
