"""Made-up accounts of the app's made-up companies, for running with no keys.

The figures of a period are the same on every run and every day. They hold together: a year is the
sum of its quarters, profit goes into equity, and the cash flow explains the change in cash.
Three companies have something odd on purpose:

- ZELQORA first published too much revenue for the quarter to September 2025, then corrected it.
- NIMBRASK never says what its debt is.
- QUOVANTA lost money in the year to March 2025.
"""

from __future__ import annotations

import random
from collections.abc import Iterator, Mapping
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from harness.market import SyntheticProvider

from harness_market.company_accounts.records import Basis, Period, Unit
from harness_market.ids import InstrumentId
from harness_market.session import IST

_FIRST_YEAR = 2022  # the first financial year starts in April of it
_WRONG_QUARTER = date(2025, 9, 30)
_LOSS_YEAR = 2024
_PROFIT = ("revenue", "other_income", "expenses", "profit_before_tax", "tax", "net_profit")
_SHEET = ("total_assets", "total_liabilities", "equity", "debt", "cash")
_FLOWS = ("operating", "investing", "financing", "net_change")


class SampleAccounts:
    name = "Sample accounts (made up)"
    synthetic = True

    def __init__(self, end: date | None = None) -> None:
        """``end`` is the last day something was published. Today when left out."""
        self._end = end or datetime.now(IST).date()
        self._symbols = {stock.symbol for stock in SyntheticProvider().instruments()}

    def rows(self, instrument: InstrumentId, /) -> Iterator[Mapping[str, object]]:
        """Consolidated accounts in crores. Nothing for a stock that is not in the sample."""
        if instrument.exchange != "NSE" or instrument.symbol not in self._symbols:
            return
        for period, period_end, figures in _periods(instrument.symbol, self._end):
            for published, statement, names, values in _versions(
                instrument.symbol, period, period_end, figures
            ):
                if published.date() <= self._end:
                    yield {
                        "statement": statement,
                        "instrument": instrument,
                        "period": period,
                        "period_end": period_end,
                        "basis": Basis.CONSOLIDATED,
                        "currency": "INR",
                        "unit": Unit.CRORE,
                        "available_at": published,
                        **{n: Decimal(values[n]).scaleb(-2) for n in names if n in values},
                    }


def _periods(symbol: str, end: date) -> Iterator[tuple[Period, date, dict[str, int]]]:
    """Each quarter and each full year, with its figures in lakhs."""
    rng = random.Random(f"accounts:{symbol}")  # noqa: S311 - made-up figures
    sales = 20_000 + int(rng.random() * 180_000)
    margin = 0.08 + rng.random() * 0.15
    equity, debt, cash = sales * 5, int(sales * 4 * rng.random()), sales // 2
    for year in range(_FIRST_YEAR, end.year + 1):
        total = dict.fromkeys(_PROFIT + _FLOWS, 0)
        lost = symbol == "QUOVANTA" and year == _LOSS_YEAR
        for quarter_end in (
            date(year, 6, 30),
            date(year, 9, 30),
            date(year, 12, 31),
            date(year + 1, 3, 31),
        ):
            sales = int(sales * (0.98 + rng.random() * 0.08))
            other = int(sales * 0.02)
            before_tax = int(sales * (-0.1 if lost else margin * (0.8 + rng.random() * 0.4)))
            tax = max(0, before_tax // 4)
            operating = before_tax - tax + int(sales * 0.03)
            financing = -int(debt * 0.06 * rng.random())
            net_change = int(sales * 0.05 * (rng.random() - 0.3))
            quarter = {
                "revenue": sales,
                "other_income": other,
                "expenses": sales + other - before_tax,
                "profit_before_tax": before_tax,
                "tax": tax,
                "net_profit": before_tax - tax,
                "operating": operating,
                "investing": net_change - operating - financing,
                "financing": financing,
                "net_change": net_change,
            }
            total = {name: total[name] + quarter[name] for name in total}
            equity += quarter["net_profit"]
            debt += financing
            cash += net_change
            liabilities = debt + int(sales * 0.8)
            sheet = {
                "total_assets": liabilities + equity,
                "total_liabilities": liabilities,
                "equity": equity,
                "debt": debt,
                "cash": cash,
            }
            if symbol == "NIMBRASK":
                del sheet["debt"]
            yield Period.QUARTER, quarter_end, quarter | sheet
        yield Period.YEAR, quarter_end, total | sheet


def _versions(
    symbol: str, period: Period, period_end: date, figures: dict[str, int]
) -> Iterator[tuple[datetime, str, tuple[str, ...], dict[str, int]]]:
    """When each statement was published, its kind, the names of its figures, and the figures."""
    first = datetime.combine(period_end + timedelta(days=35), time(17, 30), IST)
    if (symbol, period, period_end) == ("ZELQORA", Period.QUARTER, _WRONG_QUARTER):
        extra = figures["revenue"] // 20
        too_much = {n: figures[n] + extra for n in ("revenue", "profit_before_tax", "net_profit")}
        yield first, "profit_and_loss", _PROFIT, figures | too_much
        yield first + timedelta(days=40), "profit_and_loss", _PROFIT, figures
    else:
        yield first, "profit_and_loss", _PROFIT, figures
    yield first, "balance_sheet", _SHEET, figures
    yield first, "cash_flow", _FLOWS, figures
