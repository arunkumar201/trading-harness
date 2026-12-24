"""Every start checks the account before it trades.

uv run --all-packages pytest apps/api -k "recovery or reconcile" -m integration
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from core_support import CLOSES, PERSON, START, STOCK, check_the_books, one, rows
from harness.domain import InstrumentId, Price, Quality, Quantity, Quote
from harness.execution import PaperExecution
from harness.ledger import Balances, Entry, Fill
from harness.market import SyntheticProvider
from harness.paper import OrderTicket
from harness_api.audit import Audit
from harness_api.context import set_caller
from harness_api.core.commands import SetTradingState
from harness_api.core.execution import Execution
from harness_api.core.reconcile import Booked, compare, rebuild
from harness_api.core.recovery import Recovery
from harness_api.core.repository import Repository
from harness_api.db import create_sessions
from harness_api.http import ApiError
from harness_api.paper import PaperService
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

GO = SetTradingState(state="ACTIVE", reason="checked")


# --- the comparison, without a database -------------------------------------------------------


def booked(sequence: int, side: Any, quantity: int, price: str, held: int, cost: str) -> Booked:
    fill = Fill(f"o{sequence}", "A", side, quantity, Decimal(price), Decimal(1), f"o{sequence}:0")
    entry = Entry(
        sequence=sequence,
        at=datetime(2026, 12, 18, tzinfo=UTC),
        session=date(2026, 12, 18),
        postings=fill.postings(held, Decimal(cost)),
        kind="FILL",
        fill=fill,
    )
    return Booked(f"event-{sequence}", entry)


def books() -> dict[str, Any]:
    """Ten bought at 100 and four sold at 110, as each store should have it."""
    return {
        "positions": {"A": (6, Decimal(600))},
        "orders": {"o1": ("FILLED", 10), "o2": ("FILLED", 4)},
        "account": {
            "positions": {"A": {"quantity": 6, "cost": "600.00"}},
            "cash": "438.00",
            "charges": "2.00",
            "realised": "40.00",
            "orders": [{"id": "o2", "state": "FILLED", "filled_quantity": 4}],
        },
    }


OPENING = Balances({"cash": Decimal(1000), "capital": Decimal(-1000)})
TWO = [booked(1, "BUY", 10, "100", 0, "0"), booked(2, "SELL", 4, "110", 10, "1000")]


def test_reconcile_finds_nothing_in_right_books() -> None:
    assert compare(rebuild(OPENING, TWO), **books()) == []


@pytest.mark.parametrize(
    ("damage", "said"),
    [
        (
            lambda b: b["positions"].update(A=(7, Decimal(600))),
            "A quantity in positions should be 6, but is 7",
        ),
        (lambda b: b["positions"].clear(), "A quantity in positions should be 6, but is 0"),
        (
            lambda b: b["positions"].update(B=(1, Decimal(5))),
            "B quantity in positions should be 0, but is 1",
        ),
        (lambda b: b["account"].update(cash="439.00"), "cash in account should be 438, but is 439"),
        (
            lambda b: b["orders"].update(o1=("FILLED", 9)),
            "o1 filled in orders should be 10, but is 9",
        ),
        (
            lambda b: b["orders"].update(o2=("CANCELED", 4)),
            "o2 state in orders should be FILLED, but is CANCELED",
        ),
    ],
)
def test_reconcile_names_each_difference(damage: Callable[[Any], None], said: str) -> None:
    stored = books()
    damage(stored)
    assert str(compare(rebuild(OPENING, TWO), **stored)[0]) == said


def test_reconcile_gives_the_events_behind_a_value() -> None:
    stored = books()
    stored["positions"]["A"] = (7, Decimal(600))
    (found,) = compare(rebuild(OPENING, TWO), **stored)
    assert found.events == ("event-1", "event-2")


def test_reconcile_finds_a_fill_booked_twice() -> None:
    again = booked(3, "SELL", 4, "110", 6, "600")
    assert again.entry.fill is not None and TWO[1].entry.fill is not None
    twice = Booked("event-3", booked(3, "SELL", 4, "110", 6, "600").entry)
    object.__setattr__(twice.entry.fill, "fill_id", "o2:0")
    assert "books fill o2:0 again" in rebuild(OPENING, [*TWO, twice]).problems[0]


# --- a start of the real process ----------------------------------------------------------------


async def holding(replayed: Any, engine: AsyncEngine) -> Any:
    """A killed core that held ten shares."""
    core = replayed(engine.url.render_as_string(hide_password=False))
    await core.start()
    await core.trade(1)
    await core.place("one")
    await core.trade(100)
    core.end()
    return core


async def state_of(engine: AsyncEngine) -> tuple[str, str | None]:
    query = "SELECT state->'trading_state'->>'state', state->'trading_state'->>'reason' FROM "
    found = (await rows(engine, query + "paper_accounts"))[0]
    return found[0], found[1]


@pytest.mark.integration
async def test_recovery_goes_back_to_the_earlier_state_by_itself(
    replayed: Any, engine: AsyncEngine
) -> None:
    core = await holding(replayed, engine)
    await core.start()
    assert (await core.http.get("/readyz")).json() == {
        "ready": True,
        "state": "ready",
        "books": "ok",
        "limits_version": 1,
        "accounts_not_ready": 0,
    }
    assert await state_of(engine) == ("ACTIVE", None)
    assert (await core.place("two"))["status"] == "OPEN"

    await core.client.send(SetTradingState(state="HALTED", reason="Lunch"))
    core.end()
    await core.start()
    assert await state_of(engine) == ("HALTED", "Lunch")


@pytest.mark.integration
async def test_recovery_stops_on_a_changed_position_and_reconcile_names_it(
    replayed: Any, engine: AsyncEngine
) -> None:
    core = await holding(replayed, engine)
    async with engine.begin() as connection:
        await connection.execute(text("UPDATE positions SET quantity = 12"))
    await core.start()
    said = f"{STOCK} quantity in positions should be 10, but is 12"
    assert await state_of(engine) == ("HALTED", f"The books don't match: {said}.")
    assert (await core.http.get("/readyz")).json()["books"] == "differences"
    assert "reconciliation_differences_total 1.0" in (await core.http.get("/metrics")).text
    assert (await core.place("two"))["reason_code"] == "TRADING_HALTED"
    logged = next(line for line in core.log.read_text().splitlines() if "_difference" in line)
    entry = await one(engine, "SELECT id FROM ledger_entries WHERE kind = 'FILL'")
    assert json.loads(logged)["events"] == [entry]

    before = await rows(engine, "SELECT version, updated_at FROM paper_accounts")
    code, report = await reconcile(engine)
    assert code == 1
    assert report["differences"] == [
        {
            "store": "positions",
            "field": f"{STOCK} quantity",
            "expected": "10",
            "stored": "12",
            "events": [entry],
        }
    ]
    assert await rows(engine, "SELECT version, updated_at FROM paper_accounts") == before

    # A person can't trade on it either, until the row is right again.
    with pytest.raises(ApiError) as refused:
        await core.client.send(GO)
    assert refused.value.status == 409 and said in refused.value.message
    async with engine.begin() as connection:
        await connection.execute(text("UPDATE positions SET quantity = 10"))
    assert (await core.client.send(GO))["trading_state"] == "ACTIVE"
    assert (await reconcile(engine))[0] == 0


async def reconcile(engine: AsyncEngine) -> tuple[int | None, Any]:
    process = await asyncio.create_subprocess_exec(
        *(sys.executable, "-m", "harness_api.core.reconcile", "--account", "default-synthetic"),
        env=os.environ | {"DATABASE_URL": engine.url.render_as_string(hide_password=False)},
        stdout=asyncio.subprocess.PIPE,
    )
    out, _ = await process.communicate()
    return process.returncode, json.loads(out)


@pytest.mark.integration
async def test_recovery_stops_when_prices_never_arrive(replayed: Any, engine: AsyncEngine) -> None:
    core = await holding(replayed, engine)
    await core.start(price_wait=1.5, feed=False)
    assert await state_of(engine) == ("HALTED", f"No fresh price came for {STOCK} after a start.")
    await check_the_books(engine)


@pytest.mark.integration
async def test_recovery_says_so_while_it_waits(replayed: Any, engine: AsyncEngine) -> None:
    core = await holding(replayed, engine)
    starting = asyncio.create_task(core.start(feed=False))
    seen: set[str] = set()
    async with asyncio.timeout(30):
        while "recovering" not in seen:
            await asyncio.sleep(0.05)
            try:
                reply = await core.http.get("/readyz")
            except Exception:  # noqa: S112 - it isn't listening yet
                continue
            assert reply.status_code == 503
            seen.add(reply.json()["state"])
    with pytest.raises(ApiError):
        await core.place("two")
    await core.trade(1)
    await starting
    assert await state_of(engine) == ("ACTIVE", None)


# --- an order whose answer was lost -------------------------------------------------------------


class Venue(PaperExecution):
    """One that outlives core, as a real one would."""

    submitted: list[str]

    def submit(self, order: Any) -> None:
        self.submitted.append(order.id)
        super().submit(order)


@pytest.mark.integration
@pytest.mark.parametrize("arrived", [True, False])
async def test_recovery_asks_the_venue_about_a_lost_order(
    engine: AsyncEngine, arrived: bool
) -> None:
    set_caller(PERSON)
    now = START
    sessions = create_sessions(engine)
    venue = Venue(lambda: now)
    venue.submitted = []

    def trade(sequence: int) -> Quote:
        return Quote(
            instrument_id=InstrumentId.of(STOCK),
            last=Price("106.15"),
            exchange_ts=now,
            received_ts=now,
            sequence=sequence,
            provider="sample",
            quality=Quality.SIMULATED,
        )

    def start() -> tuple[PaperService, Execution, Recovery]:
        provider = SyntheticProvider(end=CLOSES)
        paper = PaperService(sessions, provider, Audit("test"), clock=lambda: now)
        paper.repository = Repository(paper.account_id)
        execution = Execution(paper, venue, lambda: now)
        return paper, execution, Recovery(paper, execution)

    paper, execution, recovery = start()
    await recovery.run()
    execution.see(trade(1))
    order = await paper.place(OrderTicket(symbol=STOCK, side="BUY", quantity=10))
    if arrived:  # it went out, filled in part, and core died before it heard
        saved = paper.saved
        assert saved is not None
        now += timedelta(seconds=1)
        execution._tell_adapter(saved[1])
        now += timedelta(seconds=1)
        venue.on_quote(trade(2), Quantity(4))
    sent = list(venue.submitted)

    paper, execution, recovery = start()
    execution.see(trade(3))
    await recovery.run()
    now += timedelta(seconds=1)
    await execution.on_trade(trade(4), Quantity(100))
    assert venue.submitted == sent == ([order.id] if arrived else [])  # never a second time
    state, filled = (await rows(engine, "SELECT state, filled_quantity FROM orders"))[0]
    if arrived:
        assert (state, filled) == ("FILLED", 10)
        assert await one(engine, "SELECT count(*) FROM fills") == 2
    else:
        assert (state, filled) == ("REJECTED", 0)
    assert await state_of(engine) == ("ACTIVE", None)
    await check_the_books(engine)
