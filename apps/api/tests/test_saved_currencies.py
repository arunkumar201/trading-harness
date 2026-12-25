"""An account with rupees and dollars in the database, next to one that has only rupees.

The app gives no account exchange rates, so none can have dollars there yet. Here one gets them.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import pytest
from harness.ledger import Entry
from harness.orders import OrderView, Side
from harness.paper import CURRENCIES_VERSION, STATE_VERSION, OrderTicket, PaperAccount
from harness.risk import RiskLimits
from harness.testing import FrameProvider, SessionClock, frame
from harness.tools import ToolError
from harness_api.audit import Audit
from harness_api.context import Caller, Role, set_caller
from harness_api.core import document
from harness_api.core.envelopes import to_envelope
from harness_api.core.reconcile import examine
from harness_api.core.repository import Repository
from harness_api.db import (
    AuditRow,
    FillRow,
    LedgerEntryRow,
    LedgerLineRow,
    OutboxRow,
    PaperAccountRow,
    PositionRow,
    create_engine,
    create_sessions,
    downgrade,
    migrate,
)
from harness_api.paper import PaperService
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine

IN, US = "INFY", "NYSE:HARBYLUX"
ADMIN = Caller("session", role=Role.ADMIN, session="abc", fresh=True)
WHY: dict[str, Any] = {"operator": "arun", "reason": "a reason"}


class Desk:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine, self.sessions = engine, create_sessions(engine)
        prices = {IN: [1500, 1500, 1520, 1510, 1500, 1500], US: [64, 64, 65, 66, 66, 66]}
        self.prices = FrameProvider(frame(prices, start="2026-12-07"), 1)
        self.clock = SessionClock(self.prices)

    async def open(self, *, rates: bool = True, rows: bool = True) -> PaperService:
        """``rates``: whether it can have dollars. ``rows``: whether ``core`` runs it."""
        service = PaperService(
            self.sessions,
            self.prices,
            Audit("test"),
            clock=self.clock,
            rates=(lambda currency, day: Decimal("85.40")) if rates else None,
        )
        if rows:
            service.repository = Repository(service.account_id)
        await service.recover()
        return service

    async def rows(self, table: Any, *by: Any) -> list[Any]:
        async with self.sessions() as session:
            return list(await session.scalars(select(table).order_by(*by)))

    async def stored(self) -> dict[str, Any]:
        ((state),) = [row.state for row in await self.rows(PaperAccountRow)]
        return dict(state)

    async def differences(self, service: PaperService) -> list[str]:
        async with self.sessions() as session:
            return [str(d) for d in (await examine(session, service.account_id)).differences]

    async def day(self, service: PaperService) -> None:
        self.prices.advance()
        await service.snapshot()


@pytest.fixture
async def desk(database_url: str, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Desk]:
    monkeypatch.setenv("US_SAMPLE_MARKET", "true")
    set_caller(ADMIN)
    engine = create_engine(database_url)
    await migrate(engine)
    yield Desk(engine)
    await engine.dispose()


async def with_dollars(service: PaperService, dollars: str = "20000.00") -> None:
    def start(account: PaperAccount) -> None:
        limits = RiskLimits(max_order_value=Decimal(2_000_000), max_position_pct=60)
        account.set_limits(limits, **WHY)
        account.reset(Decimal(1_000_000), other_cash={"USD": Decimal(dollars)}, **WHY)

    await service.apply(start, "trading.reset", "a reason")


async def order(service: PaperService, symbol: str, quantity: int, side: Side = "BUY") -> OrderView:
    return await service.place(OrderTicket(symbol=symbol, side=side, quantity=quantity))


async def sums(desk: Desk) -> dict[tuple[str, str], Decimal]:
    """The ledger rows added up by currency and account."""
    currencies = {row.id: row.currency for row in await desk.rows(LedgerEntryRow)}
    found: dict[tuple[str, str], Decimal] = {}
    for line in await desk.rows(LedgerLineRow):
        key = currencies[line.entry_id], line.ledger_account
        found[key] = found.get(key, Decimal(0)) + line.amount
    return found


async def test_every_row_names_its_currency_and_each_balances_alone(desk: Desk) -> None:
    service = await desk.open()
    await with_dollars(service)
    await order(service, US, 100)
    await order(service, IN, 10)
    await desk.day(service)
    await desk.day(service)
    await order(service, US, 40, "SELL")
    await desk.day(service)

    fills = {(row.price, row.currency) for row in await desk.rows(FillRow)}
    assert fills == {
        (Decimal("64.05"), "USD"),
        (Decimal("1500.75"), "INR"),
        (Decimal("65.95"), "USD"),
    }
    held = {row.instrument_id: (row.quantity, row.currency) for row in await desk.rows(PositionRow)}
    assert held == {f"NSE:{IN}": (10, "INR"), US: (60, "USD")}
    kinds = [
        (row.kind, row.currency) for row in await desk.rows(LedgerEntryRow, LedgerEntryRow.sequence)
    ]
    assert kinds.count(("FILL", "USD")) == 2 and kinds.count(("FILL", "INR")) == 1
    assert kinds.count(("RESET", "USD")) == 1

    total = await sums(desk)
    shown = {b.currency: b for b in (await service.snapshot()).balances}
    for currency in ("INR", "USD"):
        assert sum(v for (c, _), v in total.items() if c == currency) == 0
        assert total[currency, "cash"] == shown[currency].cash
        assert total[currency, "charges"] == shown[currency].charges_paid
        assert -total.get((currency, "realised"), Decimal(0)) == shown[currency].realised_pnl
    assert shown["USD"].realised_pnl == 76  # 40 shares, bought at 64.05 and sold at 65.95
    assert await desk.differences(service) == []


async def test_a_us_order_without_enough_dollars_is_refused_and_changes_no_books(
    desk: Desk,
) -> None:
    service = await desk.open()
    await with_dollars(service, "100.00")
    before = await sums(desk)
    refused = await order(service, US, 2)
    assert (refused.status, refused.reason_code) == ("REJECTED", "INSUFFICIENT_CASH")
    await desk.day(service)
    assert await sums(desk) == before


async def test_the_app_gives_no_rates_so_it_takes_no_us_order(desk: Desk) -> None:
    service = await desk.open(rates=False)
    with pytest.raises(ToolError, match="takes no orders here"):
        await order(service, US, 1)
    with pytest.raises(ToolError, match="no exchange rate for USD"):
        await with_dollars(service)


async def test_an_account_with_dollars_opens_again_and_an_older_app_refuses_it(desk: Desk) -> None:
    service = await desk.open()
    await with_dollars(service)
    await order(service, US, 100)
    await desk.day(service)
    before = await service.snapshot()
    stored = await desk.stored()
    assert stored["version"] == 5 and stored["orders"] == [] and stored["order_ids"]

    again = await desk.open()
    assert (await again.look())[0] == "ACTIVE"
    assert await again.snapshot() == before
    # Not even one that has no rates loses a figure, and it can still be stopped.
    plain = await desk.open(rates=False)
    assert await plain.snapshot() == before
    assert (await plain.set_trading_state("HALTED", "lunch")).trading_state == "HALTED"

    # The way back puts the orders in again, but the version still says that dollars are in it.
    assert await document.join(desk.sessions) == (1, 1)
    joined = await desk.stored()
    assert joined["version"] == CURRENCIES_VERSION and joined["orders"]
    assert STATE_VERSION not in (stored["version"], joined["version"])


async def test_rows_can_start_from_an_account_that_already_has_dollars(desk: Desk) -> None:
    api = await desk.open(rows=False)
    await with_dollars(api)
    await order(api, US, 100)
    await order(api, IN, 10)
    await desk.day(api)
    core = await desk.open()
    async with desk.sessions.begin() as session:
        await Repository(core.account_id).level(session)
    openings = [
        (row.kind, row.instrument_id, row.currency)
        for row in await desk.rows(LedgerEntryRow, LedgerEntryRow.sequence.desc())
    ]
    assert openings == [
        ("OPENING", None, "INR"),
        ("OPENING", None, "USD"),
        ("OPENING", f"NSE:{IN}", "INR"),
        ("OPENING", US, "USD"),
    ]
    await order(core, US, 5)
    await desk.day(core)
    assert await desk.differences(core) == []


@pytest.mark.parametrize(
    ("table", "values", "told"),
    [
        (PositionRow, {"currency": "INR"}, f"{US} currency in positions should be USD, but is INR"),
        (PositionRow, {"cost": Decimal(1)}, f"{US} cost in positions should be 6405, but is 1"),
    ],
)
async def test_the_books_are_compared_for_each_currency(
    desk: Desk, table: Any, values: dict[str, Any], told: str
) -> None:
    service = await desk.open()
    await with_dollars(service)
    await order(service, US, 100)
    await desk.day(service)
    async with desk.sessions.begin() as session:
        await session.execute(update(table).values(**values))
    assert await desk.differences(service) == [told]


async def test_dollars_missing_from_the_saved_account_are_found(desk: Desk) -> None:
    service = await desk.open()
    await with_dollars(service)
    stored = await desk.stored()
    stored["purses"]["USD"]["cash"] = "19999.00"
    async with desk.sessions.begin() as session:
        await session.execute(
            update(PaperAccountRow).values(state=stored, version=PaperAccountRow.version)
        )
    assert "USD cash in account should be 20000, but is 19999" in await desk.differences(service)


async def test_the_events_and_the_activity_log_name_dollars(desk: Desk) -> None:
    service = await desk.open()
    await with_dollars(service)
    await order(service, US, 100)
    await desk.day(service)
    sent = [to_envelope(row.payload) for row in await desk.rows(OutboxRow, OutboxRow.seq)]
    (fill,) = [e.payload for e in sent if e.type == "order.filled.v1"]
    assert (fill.currency, fill.price.currency, fill.charges.currency) == ("USD",) * 3
    (posted,) = [e.payload for e in sent if e.type == "ledger.posted.v1"]
    assert {(line.account, line.amount, line.amount.currency) for line in posted.lines} == {
        ("cash", Decimal("20000.00"), "USD"),
        ("capital", Decimal("-20000.00"), "USD"),
    }
    log = [json.loads(row.after) for row in await desk.rows(AuditRow, AuditRow.seq) if row.after]
    assert any(after.get("other_cash") == {"USD": "20000.00"} for after in log)


async def test_performance_is_of_the_whole_account_in_rupees(desk: Desk) -> None:
    service = await desk.open()
    await with_dollars(service)
    await order(service, US, 100)
    await desk.day(service)
    await desk.day(service)
    found = await service.performance()
    # 20,000 dollars at 85.40 beside ten lakh rupees. Then 100 shares went from 64.05 to 65.00 and
    # one cent was charged: 94.99 dollars more, which are 8,112.146 rupees.
    assert found.points[0].equity == Decimal("2708000.00")
    assert found.points[-1].equity == Decimal("2716112.15")


# --- the migration --------------------------------------------------------------------------------


async def test_the_past_is_in_rupees_and_the_migration_changes_none_of_it(desk: Desk) -> None:
    service = await desk.open(rates=False)
    await order(service, IN, 10)
    await desk.day(service)
    before, shown, booked = await desk.stored(), await service.snapshot(), await sums(desk)
    assert before["version"] == 3
    await downgrade(desk.engine, "0117")
    async with desk.engine.connect() as connection:
        names = (await connection.execute(text("SELECT * FROM ledger_entries"))).keys()
    assert "currency" not in names
    await migrate(desk.engine)
    assert json.dumps(await desk.stored()) == json.dumps(before)
    assert await sums(desk) == booked
    assert {currency for currency, _ in booked} == {"INR"}
    again = await desk.open(rates=False)
    assert await again.snapshot() == shown
    assert await desk.differences(again) == []


async def test_the_migration_is_not_undone_while_there_are_dollars(desk: Desk) -> None:
    service = await desk.open()
    await with_dollars(service)
    with pytest.raises(RuntimeError, match="aren't in rupees"):
        await downgrade(desk.engine, "0117")
    assert {row.currency for row in await desk.rows(LedgerEntryRow)} == {"INR", "USD"}


async def test_an_entry_saved_without_a_currency_is_in_rupees(desk: Desk) -> None:
    service = await desk.open(rates=False)
    await order(service, IN, 1)
    await desk.day(service)
    filled = [row.payload["payload"] for row in await desk.rows(OutboxRow)]
    entries = [p["entry"] for p in filled if "entry" in p]
    assert entries and all("currency" not in e and "currency" not in e["fill"] for e in entries)
    assert {Entry.from_state(e).currency for e in entries} == {"INR"}
