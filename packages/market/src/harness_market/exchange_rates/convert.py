"""Turns an amount into another currency, and always gives back what it was and by which rate.

The one rule for rounding: work with the unrounded figure and round once, at the end, to the
smallest unit of the target currency, halves away from zero. So a total can differ from the sum of
its rounded parts, and going back to the first currency starts from ``unrounded``.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from harness_market.exchange_rates.rates import Rate, RateHistory

# shortcut: only the pair of the sample rates, until the market record (#230) names currencies
_SMALLEST_UNIT = {"INR": Decimal("0.01"), "USD": Decimal("0.01")}


@dataclass(frozen=True, slots=True)
class Amount:
    value: Decimal
    currency: str
    """ISO 4217 code, such as ``INR``."""

    def __post_init__(self) -> None:
        if not isinstance(self.value, Decimal) or not self.value.is_finite():
            raise ValueError(f"An amount is a finite Decimal, not {self.value!r}.")
        if self.currency not in _SMALLEST_UNIT:
            raise ValueError(f"The smallest unit of {self.currency!r} is not known here.")

    def rounded(self) -> Amount:
        unit = _SMALLEST_UNIT[self.currency]
        return Amount(self.value.quantize(unit, rounding=ROUND_HALF_UP), self.currency)


@dataclass(frozen=True, slots=True)
class Conversion:
    original: Amount
    converted: Amount
    """Rounded, for showing."""
    unrounded: Amount
    """For more sums and for the way back. Decimal keeps 28 digits of it."""
    rate: Rate | None
    """As published, with its source and time. None when the currency stayed the same."""


@dataclass(frozen=True, slots=True)
class Total:
    amount: Amount
    parts: tuple[Conversion, ...]


def convert(amount: Amount, to: str, at: datetime, rates: RateHistory) -> Conversion:
    """``amount`` in ``to``, by the rate known at ``at``. Raises ``NoRate`` when there is none."""
    if amount.currency == to:
        return Conversion(amount, amount.rounded(), amount, None)
    rate = rates.rate_at(amount.currency, to, at)
    value = amount.value * rate.value if rate.quote == to else amount.value / rate.value
    unrounded = Amount(value, to)
    return Conversion(amount, unrounded.rounded(), unrounded, rate)


def total(amounts: Iterable[Amount], to: str, at: datetime, rates: RateHistory) -> Total:
    """The sum in ``to``. One amount without a rate raises ``NoRate``, so no part goes missing."""
    parts = tuple(convert(amount, to, at, rates) for amount in amounts)
    # Added up before the rate: divided parts each lose a digit, and half a unit then rounds down.
    sums: dict[str, Decimal] = {}
    for part in parts:
        value, currency = part.original.value, part.original.currency
        sums[currency] = sums.get(currency, Decimal(0)) + value
    converted = (convert(Amount(value, own), to, at, rates) for own, value in sums.items())
    exact = sum((part.unrounded.value for part in converted), Decimal(0))
    return Total(Amount(exact, to).rounded(), parts)
