"""Works the account out again from its fills, and compares the result with what is stored.

``python -m harness_api.core.reconcile --account default-synthetic`` prints the report as JSON. It
changes nothing and needs no lease. It exits with 1 when something differs.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from harness.domain import RUPEES, InstrumentId
from harness.ledger import POSITION, Balances, Entry, Fill, Ledger
from harness.markets import currency_of
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.context import Caller, set_caller
from harness_api.core.repository import OPENING, Repository
from harness_api.db import (
    FillRow,
    LedgerEntryRow,
    LedgerLineRow,
    OrderEventRow,
    OrderRow,
    PaperAccountRow,
    PositionRow,
    create_engine,
    create_sessions,
)
from harness_api.settings import Settings
from harness_api.trader_accounts import organisation_of

SHOW_EVENTS = 20
_ZERO = Decimal(0)


@dataclass(frozen=True, slots=True)
class Difference:
    """One stored value that isn't what the fills give."""

    store: str
    """``positions``, ``orders``, ``ledger`` or ``account``, which is the saved document."""
    field: str
    expected: str
    stored: str
    events: tuple[str, ...] = ()
    """Ids in ``domain_events`` of the newest events behind the expected value."""

    def __str__(self) -> str:
        return f"{self.field} in {self.store} should be {self.expected}, but is {self.stored}"


@dataclass(frozen=True, slots=True)
class Report:
    account_id: str
    checked_at: datetime
    fills: int
    differences: tuple[Difference, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.differences

    def to_json(self) -> dict[str, Any]:
        return {
            "account": self.account_id,
            "checked_at": self.checked_at.isoformat(),
            "fills": self.fills,
            "ok": self.ok,
            "differences": [asdict(d) for d in self.differences],
        }


@dataclass(frozen=True, slots=True)
class Booked:
    """One ledger entry as stored."""

    event_id: str
    entry: Entry


@dataclass(slots=True)
class Rebuilt:
    balances: Balances
    problems: list[str]
    filled: dict[str, int] = field(default_factory=dict)
    """Shares filled by order id."""
    events: dict[str, tuple[str, ...]] = field(default_factory=dict)
    """The newest event ids by ledger account and by order id. An account that isn't in rupees has
    its currency in front, as in ``USD cash``."""


def rebuild(opening: Balances, booked: Sequence[Booked]) -> Rebuilt:
    """Cash, holdings and filled shares, from nothing but the opening balances and the fills."""
    entries = [b.entry for b in booked]
    folded = entries[0].sequence - 1 if entries else 0
    balances, problems = Ledger(opening=opening, folded=folded, _entries=entries).replay()
    filled: dict[str, int] = defaultdict(int)
    events: dict[str, list[str]] = defaultdict(list)
    for each in booked:
        for account in each.entry.postings:
            events[_named(each.entry.currency, account)].append(each.event_id)
        if (fill := each.entry.fill) is not None:
            filled[fill.order_id] += fill.quantity
            events[fill.order_id].append(each.event_id)
    newest = {name: tuple(ids[-SHOW_EVENTS:]) for name, ids in events.items()}
    return Rebuilt(balances, problems, dict(filled), newest)


def _named(currency: str, name: str) -> str:
    return name if currency == RUPEES else f"{currency} {name}"


def compare(
    right: Rebuilt,
    *,
    positions: Mapping[str, tuple[int, Decimal]],
    orders: Mapping[str, tuple[str, int]],
    account: Mapping[str, Any],
    currencies: Mapping[str, str] | None = None,
) -> list[Difference]:
    """What differs. ``positions`` is quantity and cost by symbol, ``orders`` state and filled
    shares by id, and ``account`` the saved document. ``currencies`` are those of ``positions``."""
    found = [Difference("ledger", "ledger", "consistent", p) for p in right.problems]

    def check(store: str, name: str, expected: object, stored: object, about: str) -> None:
        if expected != stored:
            events = right.events.get(about, ())
            found.append(Difference(store, name, _plain(expected), _plain(stored), events))

    balances = right.balances
    held = {s: (p["quantity"], Decimal(p["cost"])) for s, p in account["positions"].items()}
    for store, stored in (("positions", positions), ("account", held)):
        for symbol in sorted(balances.shares.keys() | stored.keys()):
            quantity, cost = stored.get(symbol, (0, _ZERO))
            currency = currency_of(symbol)
            about = _named(currency, POSITION + symbol)
            check(store, f"{symbol} quantity", balances.shares.get(symbol, 0), quantity, about)
            right_cost = balances.get(POSITION + symbol, currency)
            check(store, f"{symbol} cost", right_cost, cost, about)
    for symbol, currency in (currencies or {}).items():
        about = _named(currency_of(symbol), POSITION + symbol)
        check("positions", f"{symbol} currency", currency_of(symbol), currency, about)
    purses = {RUPEES: account, **account.get("purses", {})}
    for currency in dict.fromkeys((*purses, *balances.currencies)):
        for name, sign in (("cash", 1), ("charges", 1), ("realised", -1)):
            saved = Decimal(purses.get(currency, {}).get(name, 0))
            about = _named(currency, name)
            check("account", about, sign * balances.get(name, currency), saved, about)
    for order_id, (_, filled) in orders.items():
        check("orders", f"{order_id} filled", right.filled.get(order_id, 0), filled, order_id)
    for order in account["orders"]:
        if order["id"] in orders:  # those from before the order tables have no row
            state, filled = orders[order["id"]]
            check("orders", f"{order['id']} state", order["state"], state, order["id"])
            name = f"{order['id']} filled"
            check("account", name, right.filled.get(order["id"], 0), order["filled_quantity"], name)
    return found


def _plain(value: object) -> str:
    return f"{value.normalize():f}" if isinstance(value, Decimal) else str(value)


async def examine(session: AsyncSession, account_id: str) -> Report:
    """Compare what is stored. Reads one snapshot, and leaves any change to be rolled back."""
    if session.get_bind().dialect.name == "postgresql":
        await session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    # Where the API saved beside core, the rows are first brought level, as core itself does.
    state = await Repository(account_id).level(session)
    now = datetime.now(UTC)
    if state is None:
        return Report(account_id, now, 0)
    opening, booked = await _ledger(session, account_id)
    stored_positions = (
        await session.execute(
            select(
                PositionRow.instrument_id,
                PositionRow.quantity,
                PositionRow.cost,
                PositionRow.currency,
            ).where(PositionRow.account_id == account_id)
        )
    ).all()
    # Orders from before the order tables have a filled number and no fills, so ask for an event.
    known = select(OrderEventRow.order_id).where(OrderEventRow.order_id == OrderRow.id).exists()
    stored_orders = await session.execute(
        select(OrderRow.id, OrderRow.state, OrderRow.filled_quantity).where(
            OrderRow.account_id == account_id, known
        )
    )
    differences = compare(
        rebuild(opening, booked),
        positions={
            InstrumentId(row.instrument_id).key: (row.quantity, row.cost)
            for row in stored_positions
        },
        currencies={InstrumentId(row.instrument_id).key: row.currency for row in stored_positions},
        orders={order_id: (state, filled) for order_id, state, filled in stored_orders},
        account=state,
    )
    loose = await session.scalar(
        select(func.count())
        .select_from(FillRow)
        .join(OrderRow, OrderRow.id == FillRow.order_id)
        .outerjoin(LedgerEntryRow, LedgerEntryRow.fill_id == FillRow.id)
        .where(OrderRow.account_id == account_id, LedgerEntryRow.id.is_(None))
    )
    if loose:
        differences.append(Difference("ledger", "fills without an entry", "0", str(loose)))
    count = sum(b.entry.fill is not None for b in booked)
    return Report(account_id, now, count, tuple(differences))


async def _ledger(session: AsyncSession, account_id: str) -> tuple[Balances, list[Booked]]:
    # shortcut: reads the whole ledger, add a yearly closing entry if a start gets slow
    lines: dict[str, dict[str, Decimal]] = defaultdict(dict)
    for entry_id, name, amount in await session.execute(
        select(LedgerLineRow.entry_id, LedgerLineRow.ledger_account, LedgerLineRow.amount)
        .join(LedgerEntryRow, LedgerEntryRow.id == LedgerLineRow.entry_id)
        .where(LedgerEntryRow.account_id == account_id)
    ):
        lines[entry_id][name] = amount
    rows: Iterable[Any] = await session.execute(
        select(LedgerEntryRow, FillRow, OrderRow.side)
        .outerjoin(FillRow, FillRow.id == LedgerEntryRow.fill_id)
        .outerjoin(OrderRow, OrderRow.id == FillRow.order_id)
        .where(LedgerEntryRow.account_id == account_id)
        .order_by(LedgerEntryRow.sequence)
    )
    opening, booked = Balances(), []
    for row, fill, side in rows:
        symbol = None if row.instrument_id is None else InstrumentId(row.instrument_id).key
        entry = Entry(
            sequence=row.sequence,
            at=row.at,
            session=row.session,
            postings=lines[row.id],
            kind="FILL" if row.kind == OPENING else row.kind,
            fill=None
            if fill is None
            else Fill(
                order_id=fill.order_id,
                symbol=symbol or "",
                side=side,
                quantity=fill.quantity,
                price=fill.price,
                charges=fill.charges,
                fill_id=fill.id,
                currency=fill.currency,
            ),
            symbol=None if fill is not None else symbol,
            shares=0 if fill is not None else row.shares,
            operator=row.operator,
            reason=row.reason,
            currency=row.currency,
        )
        if row.kind == OPENING:
            opening.apply(entry)
        else:
            booked.append(Booked(row.id, entry))
    return opening, booked


async def main(arguments: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m harness_api.core.reconcile")
    parser.add_argument("--account", required=True, help="such as default-synthetic")
    account_id = parser.parse_args(arguments).account
    engine = create_engine(Settings().database_url.get_secret_value(), 1)
    try:
        set_caller(Caller(organisation_id=organisation_of(account_id)))
        async with create_sessions(engine)() as session:  # never committed
            known = await session.get(PaperAccountRow, account_id)
            await session.rollback()
            if known is None:
                print(f"There is no saved account {account_id}.", file=sys.stderr)
                return 2
            report = await examine(session, account_id)
    finally:
        await engine.dispose()
    print(json.dumps(report.to_json(), indent=2))
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
