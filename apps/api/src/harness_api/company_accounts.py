"""Sales, profit, debt and cash of one company as a tool, for the chat and the Company tab.

Only made-up figures so far: no source of real ones is chosen. A figure that is not known is null.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable, Iterable
from datetime import datetime
from decimal import Decimal

from harness.paper import Clock
from harness.tools import Health, Tool, ToolError, ToolInput, ToolResult
from harness_market.company_accounts import (
    AccountsSource,
    BalanceSheet,
    Basis,
    Period,
    ProfitAndLoss,
    SampleAccounts,
    Statement,
    debt_to_equity,
    growth,
    net_margin,
    read_accounts,
)
from harness_market.ids import InstrumentId
from harness_market.session import IST
from pydantic import AwareDatetime, Field

from harness_api.schemas import (
    AccountsMeta,
    AccountsPeriod,
    CompanyAccountsView,
    CompanyBalance,
    CompanyResults,
)

_SYMBOL = re.compile(r"(?:(?:NSE|BSE):)?([A-Z0-9&._-]{1,32})")


class CompanyAccountsInput(ToolInput):
    symbol: str = Field(min_length=1, max_length=40, description="Stock symbol, such as INFY.")
    # Four of each still fit in what the chat model gets to read.
    limit: int = Field(
        default=4, ge=1, le=20, description="Most quarters, and most years, to return."
    )
    known_at: AwareDatetime | None = Field(
        default=None,
        description="Show the figures as they were public at this moment. Leave out for now.",
    )


def sample_accounts(at: datetime) -> AccountsSource:
    return SampleAccounts(at.astimezone(IST).date())


class CompanyAccountsConnector:
    name = "company_accounts"
    title = "Company accounts"

    def __init__(self, clock: Clock, source: Callable[[datetime], AccountsSource]) -> None:
        """``source`` gives the accounts for a moment."""
        self._clock = clock
        self._source = source

    def tools(self) -> Iterable[Tool]:
        return (
            Tool(
                name="get_company_accounts",
                description="Sales, profit, debt and cash of one company by quarter and by year, "
                "newest first, with the day each figure became public. The only source for such "
                "figures. Amounts are in `unit` of `currency`; growth, margin and debt to equity "
                "are ratios, 0.25 is 25%. A null is not known: say so, never write 0. Say when "
                "the figures are sample data.",
                input_model=CompanyAccountsInput,
                handler=self._accounts,
            ),
        )

    async def status(self) -> tuple[Health, str]:
        if self._source(self._clock()).synthetic:
            return Health.OK, "Made-up accounts of the sample companies, for trying the app."
        return Health.OK, "Company accounts are connected."

    async def _accounts(self, args: CompanyAccountsInput) -> ToolResult:
        found = _SYMBOL.fullmatch(args.symbol.strip().upper())
        if found is None:
            raise ToolError("That isn't a stock symbol.")
        view = await asyncio.to_thread(self._read, found[1], args.limit, args.known_at)
        return ToolResult(
            summary=_words(view),
            data=view.model_dump(mode="json"),
            source=view.meta.source,
            as_of=view.meta.as_of.isoformat() if view.meta.as_of else None,
            synthetic=view.meta.synthetic,
        )

    def _read(self, symbol: str, limit: int, known_at: datetime | None) -> CompanyAccountsView:
        now = self._clock()
        at = min(known_at, now) if known_at else now
        source = self._source(at)
        # The accounts are the company's, whichever exchange the share is looked at on.
        accounts = read_accounts(source, InstrumentId.of(symbol, "NSE"))
        known = accounts.known(at)
        # Figures of the group and of the company alone don't belong in one row.
        whole = [s for s in known if s.basis is Basis.CONSOLIDATED] or known
        newest = whole[-1] if whole else None
        same = [s for s in whole if newest and s.currency == newest.currency]
        issues = [
            f"The figures to {s.period_end} do not add up as they were published."
            for s in same
            if s.mismatches()
        ]
        if len(same) < len(whole):
            issues.append("Periods in another currency are left out.")
        if accounts.rejected:
            issues.append(f"{len(accounts.rejected)} records could not be used.")
        unit = Decimal(newest.unit) if newest else Decimal(1)
        first: dict[object, datetime] = {}
        for version in sorted(accounts.statements, key=lambda s: s.available_at, reverse=True):
            first[_key(version)] = version.available_at

        def results(here: list[Statement]) -> CompanyResults | None:
            found = next((s for s in here if isinstance(s, ProfitAndLoss)), None)
            if found is None:
                return None
            return CompanyResults(
                published_at=found.available_at,
                first_published_at=first[_key(found)],
                sales=_in(unit, found, "revenue"),
                sales_growth=growth(same, found, "revenue"),
                net_profit=_in(unit, found, "net_profit"),
                net_margin=net_margin(found),
            )

        def balance(here: list[Statement]) -> CompanyBalance | None:
            found = next((s for s in here if isinstance(s, BalanceSheet)), None)
            if found is None:
                return None
            return CompanyBalance(
                published_at=found.available_at,
                first_published_at=first[_key(found)],
                debt=_in(unit, found, "debt"),
                debt_to_equity=debt_to_equity(found),
                cash=_in(unit, found, "cash"),
            )

        def periods(kind: Period) -> list[AccountsPeriod]:
            ends = sorted({s.period_end for s in same if s.period is kind}, reverse=True)
            rows = []
            for end in ends[:limit]:
                here = [s for s in same if (s.period, s.period_end) == (kind, end)]
                rows.append(
                    AccountsPeriod(period_end=end, results=results(here), balance=balance(here))
                )
            return rows

        return CompanyAccountsView(
            symbol=symbol,
            basis=newest.basis.value if newest else None,
            currency=newest.currency if newest else None,
            unit=newest.unit.name.lower() if newest else None,
            quarters=periods(Period.QUARTER),
            years=periods(Period.YEAR),
            meta=AccountsMeta(
                source=source.name,
                as_of=max((s.available_at for s in same), default=None),
                synthetic=source.synthetic,
                issues=issues,
            ),
        )


def _key(statement: Statement) -> object:
    return statement.statement, statement.period, statement.period_end, statement.basis


def _in(unit: Decimal, statement: Statement, figure: str) -> Decimal | None:
    """Every period in the unit of the newest one, whatever unit each was printed in."""
    amount = statement.amount(figure)
    return None if amount is None else amount.value / unit


def _words(view: CompanyAccountsView) -> str:
    said = [
        _period_words(view, name, rows[0])
        for name, rows in (("quarter", view.quarters), ("year", view.years))
        if rows
    ]
    if not said:
        return f"No accounts of {view.symbol} are known."
    sample = ["These are made-up sample figures."] if view.meta.synthetic else []
    return " ".join([*said, *sample, *view.meta.issues])


def _period_words(view: CompanyAccountsView, name: str, row: AccountsPeriod) -> str:
    def amount(value: Decimal | None) -> str:
        if value is None:
            return "not known"
        money = f"{'₹' if view.currency == 'INR' else f'{view.currency} '}{abs(value):,.2f}"
        unit = "" if view.unit == "one" else f" {view.unit}"
        return f"{'-' if value < 0 else ''}{money}{unit}"

    text = f"{view.symbol} in the {name} to {row.period_end}:"
    if (result := row.results) is not None:
        text += (
            f" sales {amount(result.sales)} and net profit {amount(result.net_profit)}, "
            f"public since {result.first_published_at.astimezone(IST).date()}."
        )
        if result.published_at != result.first_published_at:
            text += f" Corrected on {result.published_at.astimezone(IST).date()}."
    if (sheet := row.balance) is not None:
        text += (
            f" At its end debt was {amount(sheet.debt)} and cash {amount(sheet.cash)}, "
            f"public since {sheet.first_published_at.astimezone(IST).date()}."
        )
    return text
