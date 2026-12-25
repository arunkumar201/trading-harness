"""Figures worked out from the accounts. Each is a plain ratio (0.25 is 25%) to four places, or
None when a figure is missing or the number below the line is zero or negative."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from fractions import Fraction

from harness_market.company_accounts.records import Amount, BalanceSheet, ProfitAndLoss, Statement


def growth(known: Iterable[Statement], statement: Statement, figure: str) -> Decimal | None:
    """(this period - the same period a year earlier) / the same period a year earlier.

    ``known`` is what ``CompanyAccounts.known`` gave, so the base is the one known at that moment.
    None too when it holds no such period, or one in another currency.
    """
    now = statement.amount(figure)
    bases = [
        old
        for old in known
        if (old.instrument, old.statement, old.period, old.basis)
        == (statement.instrument, statement.statement, statement.period, statement.basis)
        # By month: February does not always end on the same day.
        and (old.period_end.year + 1, old.period_end.month)
        == (statement.period_end.year, statement.period_end.month)
    ]
    if now is None or len(bases) != 1:
        return None
    base = bases[0].amount(figure)
    if base is None or base.currency != now.currency:
        return None
    return _ratio(Amount(now.value - base.value, now.currency), base)


def net_margin(accounts: ProfitAndLoss) -> Decimal | None:
    """net profit / revenue"""
    return _ratio(accounts.amount("net_profit"), accounts.amount("revenue"))


def debt_to_equity(sheet: BalanceSheet) -> Decimal | None:
    """debt / equity"""
    return _ratio(sheet.amount("debt"), sheet.amount("equity"))


def _ratio(top: Amount | None, bottom: Amount | None) -> Decimal | None:
    if top is None or bottom is None or bottom.value <= 0:
        return None
    # Exact, then rounded once, half to even.
    return Decimal(round(Fraction(top.value) / Fraction(bottom.value) * 10**4)).scaleb(-4)
