"""Finished orders have a row each, and the saved account only names them. Nothing may get lost."""

from __future__ import annotations

import asyncio
import copy
import json
import os
import random
import sys
from collections.abc import AsyncIterator, Iterable
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from harness.intraday import OpenSession, Trade
from harness.market import ShareAction
from harness.orders import OrderTicket
from harness.paper import PaperAccount
from harness.risk import RiskLimits
from harness.testing import FrameProvider, SessionClock, frame
from harness.tools import ToolError
from harness_api.audit import Audit
from harness_api.context import Caller, Role, acting_as, set_caller
from harness_api.core import document
from harness_api.core.reconcile import examine
from harness_api.core.repository import Repository
from harness_api.db import (
    AuditRow,
    DomainEventRow,
    OrganisationRow,
    PaperAccountRow,
    PaperOrderRow,
    create_engine,
    create_sessions,
    migrate,
)
from harness_api.http import ApiError
from harness_api.paper import PaperService
from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

PRICES = {
    "A": [100, 104, 91, 112, 99, 100, 95, 108] * 6,
    "B": [50, 52, 49, 55, 61, 47, 50, 53] * 6,
}
ADMIN = Caller("session", role=Role.ADMIN, session="abc", fresh=True)


class Desk:
    """An account, its prices and its database. ``open`` stands for a start of the app."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.engine, self.sessions = engine, create_sessions(engine)
        self.prices = FrameProvider(frame(PRICES), 1)
        self.clock = SessionClock(self.prices)
        self.trading: dict[str, Trade] | None = None

    def session(self) -> OpenSession | None:
        """With ``of``, the trades of the day. There are some only while ``trading`` is set."""
        if self.trading is None:
            return None
        return OpenSession(self.prices.last_session() + timedelta(days=1))

    def of(self, symbols: Iterable[str]) -> dict[str, Trade]:
        return {s: t for s, t in (self.trading or {}).items() if s in symbols}

    async def open(self) -> PaperService:
        service = PaperService(
            self.sessions, self.prices, Audit("test"), clock=self.clock, trades=self
        )
        service.repository = Repository(service.account_id)
        await service.recover()
        return service

    async def stored(self) -> dict[str, Any]:
        async with self.sessions() as session:
            state = await session.scalar(select(PaperAccountRow.state))
        assert state is not None
        return state

    async def rows(self, table: Any, *by: Any) -> list[Any]:
        async with self.sessions() as session:
            return list(await session.scalars(select(table).order_by(*by)))

    async def copies(self) -> dict[str, Any]:
        return {row.id: row.detail for row in await self.rows(PaperOrderRow)}


@pytest.fixture
async def engines(database_url: str, tmp_path: Path) -> AsyncIterator[list[AsyncEngine]]:
    """The second one is always SQLite. The first is what TEST_DATABASE_URL says."""
    set_caller(ADMIN)
    made = [create_engine(database_url), create_engine(f"sqlite+aiosqlite:///{tmp_path / 'b.db'}")]
    for engine in made:
        await migrate(engine)
    yield made
    for engine in made:
        await engine.dispose()


@pytest.fixture
def desk(engines: list[AsyncEngine]) -> Desk:
    return Desk(engines[0])


def the_old_way(monkeypatch: Any) -> None:
    """Save the whole account in one document, exactly as the version before did."""
    monkeypatch.setattr(document, "split", lambda state: state)


def buy(key: str | None = None, quantity: int = 1, symbol: str = "A") -> OrderTicket:
    return OrderTicket(symbol=symbol, side="BUY", quantity=quantity, client_order_id=key)


async def a_past(service: PaperService, desk: Desk) -> None:
    """One order of each end, and one that waits."""
    await service.place(buy("filled", 10))
    desk.prices.advance()
    await service.cancel((await service.place(buy("cancelled"))).id)
    assert (await service.place(buy("denied", 9_000_000))).status == "REJECTED"
    await service.place(buy("waiting"))


# --- what is stored ---------------------------------------------------------------------------


async def test_the_document_holds_working_orders_and_names_the_others(desk: Desk) -> None:
    service = await desk.open()
    await a_past(service, desk)
    stored = await desk.stored()
    assert [o["client_order_id"] for o in stored["orders"]] == ["waiting"]
    copies = await desk.copies()
    keys = [copies[i]["client_order_id"] for i in stored["order_ids"]]
    assert keys == ["filled", "cancelled", "denied", "waiting"]
    # The version before must refuse it, not take the missing orders for lost ones.
    with pytest.raises(ValueError, match="version"):
        PaperAccount.from_state(stored, desk.prices)


async def test_a_new_order_writes_no_finished_one_again(desk: Desk) -> None:
    service = await desk.open()

    def place(account: PaperAccount) -> None:
        for n in range(300):
            account.cancel_order(account.place_order(buy(f"old-{n}")).id)

    await service.apply(place, "test.fill")
    first = json.dumps(await desk.stored())
    await service.place(buy("new"))
    stored = await desk.stored()
    assert len(stored["orders"]) == 1 and len(stored["order_ids"]) == 301
    assert "old-7" not in first and len(json.dumps(stored)) < 20_000


# --- the same answers as before ---------------------------------------------------------------


def script(seed: int) -> list[tuple[Any, ...]]:
    chance = random.Random(seed)  # noqa: S311 - a repeatable test
    kinds = ["place"] * 8 + ["cancel"] * 2 + ["change"] * 2 + ["next"] * 2 + ["go"] * 6
    kinds += ["trade", "split", "reset", "start", "other", "stop", "limits"]
    return [
        (
            chance.choice(kinds),
            chance.choice("AB"),
            chance.choice(["BUY", "BUY", "SELL"]),
            chance.choice([1, 5, 5, 40, 90, 400]),
            chance.choice([None, None, None, 50, 95, 100]),
            chance.randrange(12),
        )
        for _ in range(80)
    ]


async def play(desk: Desk, steps: list[tuple[Any, ...]]) -> dict[str, Any]:
    services = [await desk.open(), await desk.open()]  # as the API and core, on one account
    seen: list[Any] = []
    for n, (what, symbol, side, quantity, price, pick) in enumerate(steps):
        service = services[0]
        try:
            if what == "place":
                ticket = OrderTicket(
                    symbol=symbol,
                    side=side,
                    quantity=quantity,
                    order_type="LIMIT" if price else "MARKET",
                    price=price,
                    client_order_id=f"key-{pick}" if pick % 2 else f"new-{n}",
                )
                seen.append((await service.place(ticket)).model_dump(mode="json"))
            elif what in ("cancel", "change"):
                known = [row.id for row in await desk.rows(PaperOrderRow, PaperOrderRow.placed_at)]
                order_id = known[-1 - pick % len(known)] if known else "none"
                changed = await (
                    service.cancel(order_id)
                    if what == "cancel"
                    else service.modify(order_id, quantity=quantity)
                )
                seen.append(changed.model_dump(mode="json"))
            elif what == "trade":
                at = desk.clock()
                desk.trading = {s: Trade(Decimal(PRICES[s][pick]), at) for s in PRICES}
                await service.match()
            elif what == "split":
                on = desk.prices.close.index[desk.prices.visible].date()
                desk.prices.actions.append(ShareAction(symbol=symbol, ex_date=on, ratio=1.5))
                desk.prices.advance()
            elif what == "reset":
                await service.reset(Decimal(200_000 + quantity * 1000), "test")
            elif what == "next":
                desk.prices.advance()
            elif what == "start":
                services[0] = await desk.open()
            elif what == "other":
                services.reverse()
            elif what in ("stop", "go"):
                await service.set_trading_state("HALTED" if what == "stop" else "ACTIVE", "test")
            elif what == "limits":
                now = (await service.risk()).limits_version
                limits = RiskLimits(max_order_value=9000 + quantity * 100, version=now)
                await service.set_limits(limits, "test")
        except (ToolError, ApiError) as error:
            seen.append(str(error))
        finally:
            desk.trading = None
        seen.append((await services[0].snapshot()).model_dump(mode="json"))
        page = await services[0].orders(100)
        seen.append([order.model_dump(mode="json") for order in page[0]])
        async with desk.sessions() as session:
            assert (await examine(session, services[0].account_id)).ok
        copies, saved = await desk.copies(), services[0].saved
        assert saved is not None
        assert [copies[order["id"]] for order in saved[1]["orders"]] == saved[1]["orders"]
    assert services[0].books.status == "ok"
    events = await desk.rows(DomainEventRow, DomainEventRow.seq)
    audit = await desk.rows(AuditRow, AuditRow.seq)
    return {
        "seen": seen,
        "state": (await desk.open()).saved,
        "copies": await desk.copies(),
        "events": [(e.id, e.type, e.payload, e.account_version) for e in events],
        "audit": [(a.action, a.target, a.before, a.after, a.reason) for a in audit],
    }


@pytest.mark.parametrize("seed", range(4))
async def test_random_orders_give_the_same_as_the_old_way(
    engines: list[AsyncEngine], monkeypatch: Any, seed: int
) -> None:
    # Few enough that the account also forgets orders, as it does after 1,000.
    monkeypatch.setattr("harness.paper.KEEP_ORDERS", 6)
    steps = script(seed)
    new = await play(Desk(engines[0]), steps)
    the_old_way(monkeypatch)
    old = await play(Desk(engines[1]), steps)
    for part in old:
        assert new[part] == old[part], part
    assert len(new["copies"]) > 6


async def test_the_same_order_twice_is_placed_once_long_after_it_finished(desk: Desk) -> None:
    service = await desk.open()
    first = await service.place(buy("one", 10))
    desk.prices.advance()
    service = await desk.open()
    again = await service.place(buy("one", 10))
    assert again.id == first.id and again.status == "COMPLETE"

    def more(account: PaperAccount) -> None:
        for n in range(1000):  # as many as the account keeps
            account.cancel_order(account.place_order(buy(f"later-{n}")).id)

    await service.apply(more, "test.fill")
    service = await desk.open()
    with pytest.raises(ToolError, match="already used"):  # the account no longer keeps it
        await service.place(buy("one", 10))
    placed = await service.placed(buy("one", 10))
    assert placed is not None and placed.id == first.id
    assert len(await desk.copies()) == 1001
    assert (await service.snapshot()).positions[0].quantity == 10


async def test_an_order_that_ends_as_the_account_forgets_it_keeps_its_end(
    desk: Desk, monkeypatch: Any
) -> None:
    """The document has no trace of it then, so its row and the audit log are all there is."""
    monkeypatch.setattr("harness.paper.KEEP_ORDERS", 2)
    service = await desk.open()
    first, second = [(await service.place(buy(key))).id for key in ("first", "second")]
    desk.prices.advance()
    # Both fill at the start of this session, and the account forgets the first for the new one.
    third = await service.place(buy("third"))
    # The account is full, and a refused order is the first to go: this one goes at once.
    refused = await service.place(buy("refused", 9_000_000))
    copies = await desk.copies()
    states = {order_id: detail["status"] for order_id, detail in copies.items()}
    assert states == {
        first: "COMPLETE",
        second: "COMPLETE",
        third.id: "OPEN",
        refused.id: "REJECTED",
    }
    rows = await desk.rows(AuditRow, AuditRow.seq)
    saved = [json.loads(row.after or "{}") for row in rows]
    audited = [{order["id"] for order in state["orders"]} for state in saved]
    assert audited[-2:] == [{first, second, third.id}, {refused.id}]


async def test_a_slow_look_never_replaces_the_newer_account(desk: Desk, monkeypatch: Any) -> None:
    """``core`` tells its adapter what waits from ``saved``: an older one would cancel an order."""
    service, other = await desk.open(), await desk.open()
    await service.place(buy("one"))
    await other.place(buy("two"))  # so that the look has to read the account again
    whole, reading, go_on = document.whole, asyncio.Event(), asyncio.Event()

    async def slow(*args: Any) -> dict[str, Any]:
        state = await whole(*args)
        if not reading.is_set():
            reading.set()
            await go_on.wait()
        return state

    monkeypatch.setattr(document, "whole", slow)
    look = asyncio.create_task(service.look())
    await reading.wait()
    newest = await service.place(buy("three"))
    go_on.set()
    await look
    assert service.saved is not None
    assert newest.id in [order["id"] for order in service.saved[1]["orders"]]


# --- an account of the version before -----------------------------------------------------------


async def saved_the_old_way(desk: Desk) -> dict[str, Any]:
    with pytest.MonkeyPatch.context() as patch:
        the_old_way(patch)
        await a_past(await desk.open(), desk)
    stored = await desk.stored()
    assert stored["version"] == 2 and len(stored["orders"]) == 4
    return copy.deepcopy(stored)


async def test_an_old_account_opens_the_same_and_changes_with_the_next_order(desk: Desk) -> None:
    old = await saved_the_old_way(desk)
    service = await desk.open()
    assert service.saved is not None and service.saved[1] == old
    await service.snapshot()
    assert await desk.stored() == old  # looking changes nothing
    await service.place(buy("next"))
    stored = await desk.stored()
    assert [o["client_order_id"] for o in stored["orders"]] == ["waiting", "next"]
    again = await desk.open()
    assert again.saved is not None
    now = again.saved[1]
    assert now["orders"][:4] == old["orders"]
    for part in ("cash", "positions", "charges", "ledger", "limits", "old_client_ids"):
        assert now[part] == old[part]


async def test_an_old_account_without_its_copies_gets_them_before_orders_leave(desk: Desk) -> None:
    old = await saved_the_old_way(desk)
    filled, cancelled = (order["id"] for order in old["orders"][:2])
    async with desk.sessions.begin() as session:
        await session.execute(delete(PaperOrderRow).where(PaperOrderRow.id == filled))
        wrong = {**old["orders"][1], "reason": "not what the account says"}
        row = update(PaperOrderRow).where(PaperOrderRow.id == cancelled)
        await session.execute(row.values(detail=wrong))
    await (await desk.open()).place(buy("next"))
    copies = await desk.copies()
    assert [copies[order["id"]] for order in old["orders"]] == old["orders"]


async def test_a_change_that_fails_leaves_the_old_account_as_it_was(
    desk: Desk, monkeypatch: Any
) -> None:
    old = await saved_the_old_way(desk)
    service = await desk.open()

    async def broken(*_: Any) -> None:
        raise RuntimeError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(service, "_write_audit", broken)
        with pytest.raises(RuntimeError):
            await service.place(buy("next"))
    assert await desk.stored() == old
    assert (await service.place(buy("next"))).status == "OPEN"
    assert len(await desk.copies()) == 5


# --- a lost row -------------------------------------------------------------------------------


@pytest.mark.parametrize("lost", ["row", "end"])
async def test_a_lost_finished_order_stops_trading(desk: Desk, lost: str) -> None:
    await a_past(await desk.open(), desk)
    stored = await desk.stored()
    order_id = stored["order_ids"][0]
    mine = PaperOrderRow.id == order_id
    detail = (await desk.copies())[order_id]
    async with desk.sessions.begin() as session:
        if lost == "row":
            await session.execute(delete(PaperOrderRow).where(mine))
        else:  # the document says it is finished and its row says it isn't
            waiting = {**detail, "state": "ACCEPTED"}
            await session.execute(update(PaperOrderRow).where(mine).values(detail=waiting))
    service = await desk.open()
    assert service.books.status == "unreadable"
    assert (await service.look())[0] == "HALTED"
    with pytest.raises(ApiError):
        await service.place(buy("next"))
    async with desk.sessions() as session:
        with pytest.raises(document.LostOrders, match=order_id):
            await document.whole(session, service.account_id, stored)
    assert await desk.stored() == stored


# --- the way back -----------------------------------------------------------------------------


async def test_going_back_gives_the_version_before_all_of_the_account(desk: Desk) -> None:
    service = await desk.open()
    await a_past(service, desk)
    await service.snapshot()
    assert service.saved is not None
    version, state = service.saved
    url = desk.engine.url.render_as_string(hide_password=False)
    for expected in ("1 of 1", "0 of 1"):  # again changes nothing
        process = await asyncio.create_subprocess_exec(
            *(sys.executable, "-m", "harness_api.core.document", "--join"),
            env=os.environ | {"DATABASE_URL": url},
            stdout=asyncio.subprocess.PIPE,
        )
        out, _ = await process.communicate()
        assert process.returncode == 0 and expected in out.decode()
    assert await desk.stored() == state
    (row,) = await desk.rows(PaperAccountRow)
    assert row.version == version
    # What the version before does with it.
    account = PaperAccount.from_state(await desk.stored(), desk.prices, clock=desk.clock)
    assert account.to_state() == state and account.trading_state == "ACTIVE"
    # And forward once more.
    await (await desk.open()).place(buy("next"))
    assert len((await desk.stored())["order_ids"]) == 5


@pytest.mark.integration
async def test_going_back_reaches_every_organisation(postgres_as_app: str) -> None:
    """With the login that ``core`` has on a server, which sees one organisation at a time."""
    engine = create_engine(postgres_as_app)
    set_caller(ADMIN)
    try:
        desk = Desk(engine)
        await a_past(await desk.open(), desk)
        async with desk.sessions.begin() as session:
            row = {"id": "acme", "slug": "acme", "name": "Acme", "created_at": desk.clock()}
            await session.execute(insert(OrganisationRow).values(**row))
        with acting_as(replace(ADMIN, organisation_id="acme")):
            other = PaperService(
                desk.sessions, desk.prices, Audit("test"), clock=desk.clock, organisation="acme"
            )
            await other.recover()
            await other.cancel((await other.place(buy("theirs"))).id)
        assert await document.join(desk.sessions) == (2, 2)
        assert [o["client_order_id"] for o in (await desk.stored())["orders"]] == [
            *("filled", "cancelled", "denied", "waiting")
        ]
        with acting_as(replace(ADMIN, organisation_id="acme")):
            assert [o["client_order_id"] for o in (await desk.stored())["orders"]] == ["theirs"]
    finally:
        await engine.dispose()


async def test_one_damaged_account_keeps_no_other_from_going_back(desk: Desk) -> None:
    await a_past(await desk.open(), desk)
    good = await desk.stored()
    lost = {**good, "order_ids": ["paper-gone", *good["order_ids"]]}
    async with desk.sessions.begin() as session:
        row = {"version": 1, "updated_at": desk.clock()}
        await session.execute(insert(PaperAccountRow).values(id="a-damaged", state=lost, **row))
    with pytest.raises(document.LostOrders, match=r"a-damaged.*paper-gone"):
        await document.join(desk.sessions)
    states = {row.id: row.state for row in await desk.rows(PaperAccountRow)}
    assert states.pop("a-damaged") == lost  # left as it was, and refused by both versions
    assert [state["version"] for state in states.values()] == [2]
