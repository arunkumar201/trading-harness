"""One statement of one company for one period, as it was published.

A figure that was not given is ``None``, never zero. Figures stay in the unit they were printed in;
``amount`` gives one in whole currency. A correction is a complete new record with a later
``available_at``: keep both.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import IntEnum, StrEnum
from typing import Annotated, ClassVar, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    model_validator,
)

from harness_market.ids import InstrumentId
from harness_market.session import IST


class Period(StrEnum):
    QUARTER = "quarter"
    YEAR = "year"


class Basis(StrEnum):
    CONSOLIDATED = "consolidated"
    """The company with its subsidiaries."""
    STANDALONE = "standalone"
    """The company alone."""


class Unit(IntEnum):
    """What one printed figure stands for."""

    ONE = 1
    THOUSAND = 1_000
    LAKH = 100_000
    MILLION = 1_000_000
    CRORE = 10_000_000
    BILLION = 1_000_000_000


@dataclass(frozen=True, slots=True)
class Amount:
    value: Decimal
    currency: str
    """Three letters, such as INR."""


def _figure(value: object) -> object:
    if isinstance(value, float | bool):
        raise ValueError("A figure is a Decimal, a whole number or text, never a float.")
    if isinstance(value, str) and value.strip() in ("", "-"):  # how a table shows "not given"
        return None
    return value


# 18 digits times the largest unit still fits Decimal's 28, so ``amount`` is exact.
_Figure = Annotated[
    Annotated[Decimal, Field(max_digits=18, decimal_places=4)] | None, BeforeValidator(_figure)
]
_Totals = Mapping[str, Mapping[str, int]]


class _Published(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    TOTALS: ClassVar[_Totals] = {}
    """Each total, and the figures that make it with their signs."""

    instrument: InstrumentId
    period: Period
    period_end: date
    basis: Basis
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    unit: Unit
    source: str = Field(min_length=1)
    synthetic: bool
    """Made-up or sample figures."""
    available_at: AwareDatetime
    """When the figures became public. Decides what a past view may use."""

    @model_validator(mode="after")
    def _published_after_the_period(self) -> Self:
        if self.available_at.astimezone(IST).date() <= self.period_end:
            raise ValueError("available_at is before the period was over.")
        return self

    def amount(self, figure: str) -> Amount | None:
        """One figure in whole currency. None when it was not given."""
        others = {"statement", *_Published.model_fields}
        if figure not in type(self).model_fields.keys() - others:
            raise ValueError(f"{type(self).__name__} has no figure {figure!r}.")
        value: Decimal | None = getattr(self, figure)
        return None if value is None else Amount(value * self.unit, self.currency)

    def mismatches(self) -> list[str]:
        """The totals that differ from the sum of their parts by more than rounding explains.

        A total with a missing figure can't be checked and is not listed.
        """
        out = []
        for total, parts in self.TOTALS.items():
            signs = {total: -1, **parts}
            values: dict[str, Decimal | None] = {name: getattr(self, name) for name in signs}
            given = {name: value for name, value in values.items() if value is not None}
            if len(given) < len(signs):
                continue
            off = sum((signs[name] * value for name, value in given.items()), Decimal())
            # Each printed figure can be half of its last place away from the exact one.
            exponents = (value.as_tuple().exponent for value in given.values())
            last_place = min(0, *(e for e in exponents if isinstance(e, int)))
            if abs(off) > Decimal(len(given)).scaleb(last_place) / 2:
                out.append(f"{total} is {given[total]}, but its parts make {given[total] + off}.")
        return out


# shortcut: exceptional items, the share of associates' profit and currency effects on cash have no
# field, so a company with them shows a mismatch. Add them with the first real source.
class ProfitAndLoss(_Published):
    TOTALS: ClassVar[_Totals] = {
        "profit_before_tax": {"revenue": 1, "other_income": 1, "expenses": -1},
        "net_profit": {"profit_before_tax": 1, "tax": -1},
    }

    statement: Literal["profit_and_loss"] = "profit_and_loss"
    revenue: _Figure = None
    """Sales, without other income."""
    other_income: _Figure = None
    expenses: _Figure = None
    """All of them, with interest and depreciation, before tax."""
    profit_before_tax: _Figure = None
    tax: _Figure = None
    net_profit: _Figure = None
    """After tax. A loss is negative."""


class BalanceSheet(_Published):
    """At ``period_end``."""

    TOTALS: ClassVar[_Totals] = {"total_assets": {"total_liabilities": 1, "equity": 1}}

    statement: Literal["balance_sheet"] = "balance_sheet"
    total_assets: _Figure = None
    total_liabilities: _Figure = None
    """Everything owed, ``debt`` included."""
    equity: _Figure = None
    """What belongs to all owners, minority interests included."""
    debt: _Figure = None
    """Borrowings, short and long term."""
    cash: _Figure = None
    """Cash and what counts as cash."""


class CashFlow(_Published):
    TOTALS: ClassVar[_Totals] = {"net_change": {"operating": 1, "investing": 1, "financing": 1}}

    statement: Literal["cash_flow"] = "cash_flow"
    operating: _Figure = None
    investing: _Figure = None
    financing: _Figure = None
    net_change: _Figure = None
    """In cash, over the period."""


Statement = ProfitAndLoss | BalanceSheet | CashFlow
