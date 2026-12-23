"""A trade to be charged, and what it cost."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from harness.domain.ids import InstrumentId
from harness.domain.money import Money, Price, Quantity

Side = Literal["BUY", "SELL"]
_NONE = Money("0")


class ChargeableTrade(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    day: date
    """The trading day, which decides which rates apply."""
    instrument_id: InstrumentId
    side: Side
    quantity: Quantity
    price: Price


class ChargeBreakdown(BaseModel):
    """What one trade cost, item by item."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    brokerage: Money = _NONE
    stt: Money = _NONE
    exchange: Money = _NONE
    sebi: Money = _NONE
    gst: Money = _NONE
    stamp_duty: Money = _NONE
    dp: Money = _NONE

    @property
    def total(self) -> Money:
        return sum((getattr(self, name) for name in type(self).model_fields), _NONE)

    def __add__(self, other: ChargeBreakdown) -> ChargeBreakdown:
        return ChargeBreakdown(
            **{name: getattr(self, name) + getattr(other, name) for name in type(self).model_fields}
        )


__all__ = ["ChargeBreakdown", "ChargeableTrade", "Side"]
