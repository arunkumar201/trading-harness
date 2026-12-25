"""An account in both markets in the database: saved, started again, checked and added up."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest
from harness.abroad import MarketAbroad
from harness.calendar import IST
from harness.orders import OrderTicket, OrderView, Side
from harness.paper import MARKETS_VERSION, STATE_VERSION, PaperAccount
from harness_api.audit import Audit
from harness_api.context import Caller, Role, set_caller
from harness_api.core import document
from harness_api.core.envelopes import to_envelope
from harness_api.core.reconcile import examine
from harness_api.core.recovery import Recovery
from harness_api.core.repository import Repository
from harness_api.core.usa import american_markets
from harness_api.db import (
    DomainEventRow,
    LedgerEntryRow,
    LedgerLineRow,
    OrderRow,
    OutboxRow,
    PaperAccountRow,
    PositionRow,
    create_engine,
    create_sessions,
    migrate,
)
from harness_api.intraday import SampleTrades
from harness_api.paper import PaperService
from harness_api.trader_accounts import TraderAccounts
from harness_api.worker.jobs.paper_day import PaperDays
from harness_api.worker.queue import JobQueue
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from two_markets import IN, US, Week

ADMIN = Caller("session", role=Role.ADMIN, session="abc", fresh=True)
D = Decimal


class Desk:
    def __init__(self, engine: AsyncEngine) -> None:
        self.sessions = create_sessions(engine)
        self.week = Week()
        self.open = True
        """Whether the organisation has the US market."""

    async def _abroad(self, session: AsyncSession) -> Mapping[str, MarketAbroad]:
        return american_markets(self.week.clock) if self.open else {}

    async def start(self, *, rows: bool = True) -> PaperService:
        """A process that starts. ``rows``: whether it is ``core``."""
        service = PaperService(
            self.sessions,
            self.week.india,
            Audit("test"),
            clock=self.week.clock,
            rules=self.week.rules,
            rates=self.week.rates,
            abroad=self._abroad,
        )
        if rows:
            service.repository = Repository(service.account_id)
            await Recovery(service).run()
        else:
            await service.recover()
        return service

    async def rows(self, table: Any, *by: Any) -> list[Any]:
        async with self.sessions() as session:
            return list(await session.scalars(select(table).order_by(*by)))

    async def stored(self) -> dict[str, Any]:
        return dict((await self.rows(PaperAccountRow))[0].state)

    async def differences(self, service: PaperService) -> list[str]:
        async with self.sessions() as session:
            return [str(d) for d in (await examine(session, service.account_id)).differences]


@pytest.fixture
async def desk(database_url: str, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Desk]:
    monkeypatch.setenv("US_SAMPLE_MARKET", "true")
    set_caller(ADMIN)
    engine = create_engine(database_url)
    await migrate(engine)
    yield Desk(engine)
    await engine.dispose()


async def order(service: PaperService, symbol: str, quantity: int, side: Side = "BUY") -> OrderView:
    return await service.place(OrderTicket(symbol=symbol, side=side, quantity=quantity))


async def test_the_week_through_the_database_gives_the_same_total(desk: Desk) -> None:
    """The one worked out by hand in ``test_two_markets``, with a new process after every step."""
    week = desk.week

    async def at(day: int, hour: int, minute: int = 0) -> PaperService:
        week.at(day, hour, minute)
        service = await desk.start()
        await service.snapshot()
        assert await desk.differences(service) == []
        return service

    service = await desk.start()
    await order(service, IN, 10)
    await order(service, US, 20)
    await at(23, 16)
    service = await at(24, 12)
    await order(service, US, 5)
    service = await at(26, 12)
    await order(service, IN, 4)
    await at(26, 17)
    service = await at(27, 22)
    await order(service, US, 8, "SELL")
    service = await at(28, 10)
    shown = await service.snapshot()
    assert shown.total is not None
    assert (shown.total.equity, shown.total.cash) == (D("1854198.29"), D("1760445.04"))
    assert shown.trading_state == "ACTIVE"

    held = {r.instrument_id: (r.quantity, r.currency) for r in await desk.rows(PositionRow)}
    assert held == {f"NSE:{IN}": (14, "INR"), US: (17, "USD")}
    entries = await desk.rows(LedgerEntryRow, LedgerEntryRow.sequence)
    assert [(e.kind, e.session.day, e.currency) for e in entries if e.sequence] == [
        ("GRANT", 20, "USD"),
        ("FILL", 23, "INR"),
        ("FILL", 23, "USD"),
        ("FILL", 24, "USD"),
        ("FILL", 26, "INR"),
        ("FILL", 27, "USD"),
    ]
    sums: dict[str, Decimal] = {}
    names = {e.id: e.currency for e in entries}
    for line in await desk.rows(LedgerLineRow):
        sums[names[line.entry_id]] = sums.get(names[line.entry_id], D(0)) + line.amount
    assert sums == {"INR": 0, "USD": 0}
    assert (await desk.stored())["version"] == 7


async def test_an_account_from_before_goes_on_and_gets_dollars_that_are_no_profit(
    desk: Desk,
) -> None:
    desk.open = False
    service = await desk.start()
    await order(service, IN, 10)
    desk.week.at(23, 17)
    await service.snapshot()
    stored = await desk.stored()
    assert stored["version"] == 3 and "purses" not in stored
    before = await service.performance()

    desk.open = True  # the same process: the switch counts from the next use of the account
    shown = await service.snapshot()
    assert [(b.currency, b.cash) for b in shown.balances][1] == ("USD", D("10000.00"))
    assert len([e for e in await desk.rows(LedgerEntryRow) if e.kind == "GRANT"]) == 1
    after = await service.performance()
    assert after.points[0].equity == before.points[0].equity + D("857400.00")
    assert after.total_return.value is not None and before.total_return.value is not None
    assert abs(after.total_return.value) < abs(before.total_return.value) < 0.001
    assert await desk.differences(service) == []

    await service.snapshot()
    again = await desk.start()
    await again.snapshot()
    assert len([e for e in await desk.rows(LedgerEntryRow) if e.kind == "GRANT"]) == 1


async def test_with_the_us_closed_an_account_is_saved_as_ever(desk: Desk) -> None:
    desk.open = False
    service = await desk.start()
    await order(service, IN, 10)
    desk.week.at(28, 10)
    shown = await service.snapshot()
    async with desk.sessions() as session:
        state = await document.whole(session, service.account_id, await desk.stored())
    assert state["version"] == STATE_VERSION
    assert shown.total is None and len(shown.balances) == 1

    plain = PaperAccount(
        desk.week.india, account_id=service.account_id, clock=desk.week.clock, rules=desk.week.rules
    )
    assert state.keys() == plain.to_state().keys()


@pytest.mark.parametrize("rows", [True, False], ids=["core", "api"])
async def test_closing_the_us_market_never_blocks_a_stop_or_an_indian_order(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, rows: bool
) -> None:
    """The setting is gone from the server, and accounts hold and wait for US shares."""
    service = await desk.start(rows=rows)
    await order(service, US, 10)
    desk.week.at(24, 12)
    await order(service, US, 5)

    monkeypatch.delenv("US_SAMPLE_MARKET")
    service = await desk.start(rows=rows)
    assert (await service.look())[0] == "ACTIVE"
    if rows:  # its cancelled order and its holding have rows that name the share
        waiting = [r for r in await desk.rows(OrderRow) if r.instrument_id == US]
        assert sorted(r.state for r in waiting) == ["CANCELED", "FILLED"]
        assert [r.instrument_id for r in await desk.rows(PositionRow)] == [US]
    desk.week.at(25, 12)
    assert (await order(service, IN, 1)).status == "OPEN"
    stopped = await service.set_trading_state("HALTED", "Lunch")
    assert stopped.trading_state == "HALTED"
    assert {o.status for o in stopped.orders} == {"CANCELLED", "COMPLETE"}
    if rows:
        assert await desk.differences(service) == []
    # Every event can still be told to other processes.
    assert len([to_envelope(row.payload) for row in await desk.rows(OutboxRow)]) > 5
    # And a reset takes the shares out.
    fresh = await service.reset(D(500_000), "start again")
    assert fresh.positions == [] and fresh.equity == 500_000


async def test_a_stop_holds_for_both_markets_after_a_start(
    desk: Desk,
) -> None:
    service = await desk.start()
    await order(service, IN, 1)
    await order(service, US, 1)
    await service.set_trading_state("HALTED", "Lunch")
    desk.week.at(24, 12)
    again = await desk.start()
    shown = await again.snapshot()
    assert shown.positions == [] and shown.trading_state == "HALTED"
    assert {o.status for o in shown.orders} == {"CANCELLED"}


async def test_live_indian_prices_are_never_asked_for_a_us_share(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("US_SAMPLE_MARKET")

    class Feed:
        def __getattr__(self, name: str) -> Any:
            raise AssertionError("the feed was asked")

    assert SampleTrades(Feed(), desk.week.clock).of([US]) == {}  # type: ignore[arg-type]


async def test_the_total_of_a_company_counts_us_shares_in_rupees(desk: Desk) -> None:
    service = await desk.start()
    await order(service, US, 20)
    row = (await desk.rows(PaperAccountRow))[0]
    # 20 at the last price of 51.34 are 1,026.80 dollars, at Friday's 85.80.
    assert row.at_stake == 8_809_944
    desk.week.at(24, 12)
    await service.snapshot()
    row = (await desk.rows(PaperAccountRow))[0]
    assert (row.day, row.at_stake) == (date(2026, 11, 23), 8_726_617)  # 1,017.80 at 85.74


async def test_the_evening_check_looks_up_us_fills_in_new_yorks_prices(desk: Desk) -> None:
    service = await desk.start()
    await order(service, US, 10)
    desk.week.at(24, 12)
    await service.snapshot()
    checks = PaperDays(
        JobQueue(desk.sessions),
        desk.sessions,
        TraderAccounts(desk.sessions),
        Audit("test"),
        desk.week.india,
        clock=desk.week.clock,
    )
    (fill,) = [r.payload for r in await desk.rows(DomainEventRow) if r.type == "OrderFilled"]
    assert checks._outside_the_day([fill]) == []
    wrong = json.loads(json.dumps(fill))
    wrong["entry"]["fill"]["price"] = "99.00"
    (found,) = checks._outside_the_day([wrong])
    assert found.stored == "99.00" and found.expected.startswith("from ")


async def test_an_account_that_was_abroad_is_joined_for_the_way_back_and_refused_there(
    desk: Desk,
) -> None:
    service = await desk.start()
    await order(service, US, 10)
    desk.week.now = datetime(2026, 11, 24, 12, tzinfo=IST)
    await service.snapshot()
    assert await document.join(desk.sessions) == (1, 1)
    assert (await desk.stored())["version"] == MARKETS_VERSION
    assert await (await desk.start()).snapshot() == await service.snapshot()
