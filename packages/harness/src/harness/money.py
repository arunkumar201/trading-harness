"""Rupee amounts. Money is ``Decimal``; floats appear only at the edges."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

PAISE = Decimal("0.01")
ZERO = Decimal("0.00")


def exact(value: float | Decimal) -> Decimal:
    """The number as a person would write it: 0.1 becomes 0.1, not 0.1000000000000000055."""
    return value if isinstance(value, Decimal) else Decimal(repr(float(value)))


def money(value: float | Decimal) -> Decimal:
    """Rounded to paise, halves away from zero."""
    return exact(value).quantize(PAISE, rounding=ROUND_HALF_UP)


def to_tick(price: Decimal, tick: Decimal, rounding: str) -> Decimal:
    return ((price / tick).to_integral_value(rounding=rounding) * tick).quantize(PAISE)


def inr(value: float | Decimal) -> str:
    return f"₹{value:,.2f}"
