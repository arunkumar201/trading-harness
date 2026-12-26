"""Amounts of money. They are ``Decimal``; floats appear only at the edges."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated

from pydantic import AfterValidator, Field, PlainSerializer

from harness.domain import RUPEES


def _plain(value: Decimal) -> str:
    return f"{value:f}"  # never 1E+3


Rupees = Annotated[Decimal, PlainSerializer(_plain, return_type=str, when_used="json")]
"""A model field for an amount or a price. It is text in JSON, so no reader rounds it."""

PAISE = Decimal("0.01")
"""The smallest amount, which is a cent in dollars."""
ZERO = Decimal("0.00")
_SIGNS = {RUPEES: "₹", "USD": "$"}


def exact(value: float | Decimal) -> Decimal:
    """The number as a person would write it: 0.1 becomes 0.1, not 0.1000000000000000055."""
    return value if isinstance(value, Decimal) else Decimal(repr(float(value)))


def money(value: float | Decimal) -> Decimal:
    """Rounded to paise, halves away from zero."""
    return exact(value).quantize(PAISE, rounding=ROUND_HALF_UP)


WholePaise = Annotated[Rupees, Field(max_digits=24), AfterValidator(money)]
"""Rupees that are rounded to paise when they are read. A number too long to round is invalid."""


def to_tick(price: Decimal, tick: Decimal, rounding: str) -> Decimal:
    return ((price / tick).to_integral_value(rounding=rounding) * tick).quantize(PAISE)


def inr(value: float | Decimal) -> str:
    return amount_text(value, RUPEES)


def amount_text(value: float | Decimal, currency: str) -> str:
    """The amount as a person reads it, such as ₹1,500.00 or $64.25."""
    return f"{_SIGNS.get(currency, f'{currency} ')}{value:,.2f}"
