"""Results and debt from a company's accounts, for the company researcher.

The rows are checked field by field before a word of them is used: only dates, numbers and a few
known words get through, so no text in a record can reach the model or the report.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from statistics import median
from typing import Annotated, Literal

from harness.calendar import IST
from harness.tools import ToolError
from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from harness_research.agents.base import ACCOUNTS_TOOL, Desk, issues, source
from harness_research.checkpoint import Answer, Findings
from harness_research.guard import looks_like_instructions

PERIODS = 5  # a quarter and the four before it, so the same quarter a year earlier is there
# Results are due 45 days after a quarter and 60 after a year, so newer ones should be out by then.
OLD_QUARTER_DAYS = 92 + 60
OLD_YEAR_DAYS = 365 + 60

_Number = Annotated[Decimal, Field(allow_inf_nan=False)]


class _Published(BaseModel):
    published_at: AwareDatetime
    first_published_at: AwareDatetime


class _Results(_Published):
    sales: _Number | None
    sales_growth: _Number | None
    net_profit: _Number | None
    net_margin: _Number | None


class _Balance(_Published):
    debt: _Number | None
    debt_to_equity: _Number | None
    cash: _Number | None


class _Period(BaseModel):
    period_end: date
    results: _Results | None
    balance: _Balance | None


class _Accounts(BaseModel):
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] | None
    unit: Literal["one", "thousand", "lakh", "million", "crore", "billion"] | None
    quarters: list[_Period]
    years: list[_Period]

    def money(self, value: Decimal) -> str:
        sign = {"INR": "₹", "USD": "$"}.get(self.currency or "", f"{self.currency} ")
        unit = "" if self.unit in (None, "one") else f" {self.unit}"
        return f"{'-' if value < 0 else ''}{sign}{abs(value):,.2f}{unit}"


def _known(rows: list[_Period], at: datetime) -> list[_Period]:
    """Newest first, without what was published after ``at``, even if the tool let it through."""
    kept = [
        _Period(
            period_end=row.period_end,
            results=row.results if row.results and row.results.published_at <= at else None,
            balance=row.balance if row.balance and row.balance.published_at <= at else None,
        )
        for row in rows
    ]
    return sorted(
        (row for row in kept if row.results or row.balance),
        key=lambda row: row.period_end,
        reverse=True,
    )


async def _read(desk: Desk, symbol: str) -> tuple[Answer, _Accounts]:
    answer = await desk.tool(
        ACCOUNTS_TOOL, {"symbol": symbol, "limit": PERIODS, "known_at": desk.at.isoformat()}
    )
    if looks_like_instructions(answer.source):
        raise ToolError("Their source has a name that reads like instructions to an AI.")
    try:
        found = _Accounts.model_validate(answer.data)
    except ValidationError as error:  # its words may quote the record, so they are not passed on
        raise ToolError("They came back in a form this app can't read.") from error
    return answer, found.model_copy(
        update={"quarters": _known(found.quarters, desk.at), "years": _known(found.years, desk.at)}
    )


def _percent(ratio: Decimal) -> str:
    return f"{ratio * 100:.1f}%"


def _published(what: _Published) -> str:
    said = f"published on {what.first_published_at.astimezone(IST).date()}"
    if what.published_at != what.first_published_at:
        said += f" and corrected on {what.published_at.astimezone(IST).date()}"
    return said


def _year_before(rows: list[_Period], now: _Period) -> _Period | None:
    # By month: February does not always end on the same day.
    wanted = (now.period_end.year - 1, now.period_end.month)
    return next((r for r in rows if (r.period_end.year, r.period_end.month) == wanted), None)


def _result_lines(
    symbol: str, kind: str, accounts: _Accounts, rows: list[_Period], row: _Period
) -> tuple[list[str], list[str]]:
    """What the results of one period say, and the names of the figures they lack."""
    results = row.results
    assert results is not None  # noqa: S101 (the caller picked a row that has them)
    money, missing, said = accounts.money, [], []
    if results.sales is None:
        missing.append("sales")
    else:
        said.append(f"sales {money(results.sales)}")
    if results.net_profit is None:
        missing.append("net profit")
    elif results.net_profit < 0:
        said.append(f"a net loss of {money(-results.net_profit)}")
    else:
        said.append(f"net profit {money(results.net_profit)}")
    when = f"the {kind} to {row.period_end}"
    lines = [
        f"{symbol}'s last results by {kind} are for {when}, {_published(results)}: "
        f"{' and '.join(said) or 'neither sales nor net profit is given'}."
    ]
    if results.sales_growth is None:
        missing.append("sales growth")
    else:
        lines.append(
            f"{symbol}'s sales in {when} changed {results.sales_growth * 100:+.1f}% "
            f"from the same {kind} a year earlier."
        )
    if results.net_margin is None:
        missing.append("net margin")
    else:
        line = f"{symbol}'s net margin in {when} was {_percent(results.net_margin)}"
        old = _year_before(rows, row)
        if old and old.results and old.results.net_margin is not None:
            line += f", and {_percent(old.results.net_margin)} in the {kind} to {old.period_end}"
        lines.append(f"{line}.")
    return lines, missing


def _balance_lines(
    symbol: str, accounts: _Accounts, rows: list[_Period]
) -> tuple[date, _Balance, list[str]] | None:
    row = next((r for r in rows if r.balance), None)
    if row is None or row.balance is None:
        return None
    sheet, said = row.balance, []
    if sheet.cash is not None:
        said.append(f"cash {accounts.money(sheet.cash)}")
    if sheet.debt is not None:
        text = f"debt {accounts.money(sheet.debt)}"
        if sheet.debt_to_equity is not None:
            text += f", which is {sheet.debt_to_equity:.2f} times its equity"
        said.append(text)
    if not said:
        return row.period_end, sheet, []
    lines = [f"At {row.period_end} {symbol} had {' and '.join(said)}, {_published(sheet)}."]
    old = _year_before(rows, row)
    if sheet.debt is not None and old and old.balance and old.balance.debt is not None:
        lines.append(
            f"{symbol}'s debt a year earlier, at {old.period_end}, was "
            f"{accounts.money(old.balance.debt)}."
        )
    return row.period_end, sheet, lines


async def gather_accounts(desk: Desk, peers: list[str]) -> Findings:
    """The last results beside its own past and its peers. A failure costs only these."""
    symbol, out = desk.symbol, Findings()
    no_accounts = f"Results, debt and cash of {symbol}: this report has no accounts to read."
    try:
        answer, own = await _read(desk, symbol)
    except ToolError as error:
        out.warnings.append(f"Company accounts are missing. {error}")
        out.unknown.append(no_accounts)
        return out
    said = issues(answer.data.get("meta") or {})
    out.warnings += [text for text in said if not looks_like_instructions(text)]
    everything = sorted([*own.quarters, *own.years], key=lambda r: r.period_end, reverse=True)
    if not everything:
        out.warnings.append(f"No accounts of {symbol} were public on the day of this report.")
        out.unknown.append(no_accounts)
        return out

    missing: dict[str, None] = {}
    for kind, rows in (("quarter", own.quarters), ("year", own.years)):
        row = next((r for r in rows if r.results), None)
        if row is None or row.results is None:
            missing[f"results by {kind}"] = None
            continue
        lines, lacks = _result_lines(symbol, kind, own, rows, row)
        missing |= dict.fromkeys(f"{name} of the {kind} to {row.period_end}" for name in lacks)
        out.sources.append(
            source(
                answer,
                f"accounts-{kind}",
                f"{symbol}'s results for the {kind} to {row.period_end}",
                lines,
            ).model_copy(update={"as_of": row.results.published_at.isoformat()})
        )

    balance = _balance_lines(symbol, own, everything)
    if balance is None:
        missing["debt and cash"] = None
    else:
        end, sheet, lines = balance
        missing |= dict.fromkeys(
            f"{name} at {end}"
            for name, value in (("debt", sheet.debt), ("cash", sheet.cash))
            if value is None
        )
        if lines:
            out.sources.append(
                source(
                    answer, "accounts-debt", f"{symbol}'s debt and cash at {end}", lines
                ).model_copy(update={"as_of": sheet.published_at.isoformat()})
            )
    if missing:
        out.unknown.append(f"Not in the accounts of {symbol}: {', '.join(missing)}.")

    newest = next((r.period_end for r in everything if r.results), None)
    if newest:
        allowed = OLD_QUARTER_DAYS if any(r.results for r in own.quarters) else OLD_YEAR_DAYS
        if (desk.at.astimezone(IST).date() - newest).days > allowed:
            old = f"The last results of {symbol} are old: they end on {newest}."
            out.warnings.append(old)
            # In the sources too, so the model weighs them as old.
            first = out.sources[0]
            out.sources[0] = source(
                answer, first.id, first.title, [*first.text.splitlines(), old]
            ).model_copy(update={"as_of": first.as_of})
    await _beside_peers(desk, answer, own, peers, out)
    return out


async def _beside_peers(
    desk: Desk, answer: Answer, own: _Accounts, peers: list[str], out: Findings
) -> None:
    """Growth, margin and debt against equity of the same period, whoever published it."""
    kind, rows = ("quarter", own.quarters) if own.quarters else ("year", own.years)
    mine = next((r for r in rows if r.results), None)
    if mine is None or not peers:
        return
    symbol, others, answers = desk.symbol, {}, [answer]
    for peer in peers:
        try:
            found, accounts = await _read(desk, peer)
        except ToolError:
            continue  # a peer without accounts is left out, not a reason to stop
        same = accounts.quarters if kind == "quarter" else accounts.years
        row = next((r for r in same if r.period_end == mine.period_end), None)
        if row is not None:
            others[peer] = row
            answers.append(found)

    def growth(row: _Period) -> Decimal | None:
        return row.results.sales_growth if row.results else None

    def margin(row: _Period) -> Decimal | None:
        return row.results.net_margin if row.results else None

    def debt(row: _Period) -> Decimal | None:
        return row.balance.debt_to_equity if row.balance else None

    lines = []
    when = f"the {kind} to {mine.period_end}"
    for name, read, show in (
        (f"Sales growth over a year, in {when}", growth, lambda v: f"{v * 100:+.1f}%"),
        (f"Net margin in {when}", margin, _percent),
        (f"Debt at {mine.period_end}, in times of equity", debt, lambda v: f"{v:.2f} times"),
    ):
        value = read(mine)
        theirs = {peer: v for peer, row in others.items() if (v := read(row)) is not None}
        if value is None or not theirs:
            continue
        each = ", ".join(f"{peer} {show(v)}" for peer, v in theirs.items())
        lines.append(
            f"{name}: {symbol} {show(value)}. Its peers: {each}. "
            f"Their median: {show(median(theirs.values()))}."
        )
    if not lines:
        out.warnings.append(f"The accounts of {symbol} could not be set beside its peers.")
        return
    dates = [
        part.published_at
        for row in (mine, *others.values())
        for part in (row.results, row.balance)
        if part
    ]
    beside = source(answer, "accounts-peers", f"{symbol}'s accounts beside its peers", lines)
    out.sources.append(
        beside.model_copy(
            update={
                "as_of": max(dates).isoformat(),
                "provider": ", ".join(dict.fromkeys(a.source for a in answers)),
                "available_at": max(a.available_at for a in answers),
                "synthetic": any(a.synthetic for a in answers),
            }
        )
    )
