"""Kill core while several traders of one company trade at once, each in an account of their own.

Every kill hits all of them. Afterwards each has just the trades that they asked for, and the books
of each match. As in ``test_crash.py``, the kills are real and so is the process.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import random
import signal
from collections.abc import Sequence
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from api_support import until
from core_support import PRICE, STOCK, ReplayedCore, one, rows
from day_fills import Market
from harness.paper import OrderTicket
from harness.risk import RiskLimits
from harness_api.context import Caller, Role, acting_as
from harness_api.core.commands import PlaceOrder
from harness_api.core.points import Point
from harness_api.core.reconcile import examine
from harness_api.db import create_sessions
from harness_api.http import ApiError
from harness_api.trader_accounts import account_id_of
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.integration

TRADERS = 6
HOWS: Sequence[tuple[Point | None, bool]] = (
    ("before_commit", False),
    ("after_commit", False),
    ("before_commit", True),
    ("after_commit", True),
    ("before_publish", False),
    ("after_publish", False),
    (None, False),
)


class Company(ReplayedCore):
    def __init__(self, engine: AsyncEngine, folder: Path, redis_url: str) -> None:
        url = engine.url.render_as_string(hide_password=False)
        super().__init__(url, folder, redis_url)
        self.engine = engine
        self.market = Market(redis_url)
        self.traders = [
            Caller("session", role=Role.TRADER, user=f"t{n}", user_id=f"{n:032x}")
            for n in range(TRADERS)
        ]

    def environment(self) -> dict[str, str]:
        return {"REPLAY_FILLS": "day"}

    async def open_accounts(self) -> None:
        async with self.engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO company_paper VALUES ('default', true, 1000000000, 30000000, "
                    "CAST(:limits AS jsonb), 'test', 'test', 'ACTIVE', '', "
                    """'{"kind": "PERSON", "id": "test"}')"""
                ),
                {"limits": json.dumps(RiskLimits().to_state())},
            )
            for n, trader in enumerate(self.traders):
                await connection.execute(
                    text("INSERT INTO trader_accounts VALUES (:id, 'default', :owner, now())"),
                    {"id": f"{n:012x}", "owner": trader.user_id},
                )

    async def begin(self) -> None:
        """Until every account takes orders."""
        await self.start(feed=False)

        assert self.process is not None
        # Not those of the process that was killed, which last a few seconds longer.
        mine = f"holder LIKE '%:{self.process.pid}:%'"

        async def everyone() -> bool:
            held = f"SELECT count(*) FROM account_leases WHERE {mine}"  # noqa: S608
            answer = (await self.http.get("/readyz")).json()
            return answer["accounts_not_ready"] == 0 and await one(self.engine, held) > TRADERS

        await until(everyone, 40)

    async def price(self) -> None:
        self.now += timedelta(seconds=2)
        self.market.price(STOCK, PRICE, self.now)
        await self.market.publish(self.http, self.now)

    async def round(self, number: int) -> None:
        """Everyone buys at the same moment, each another number of shares, and all of it fills."""

        async def buy(n: int, trader: Caller) -> None:
            ticket = OrderTicket(symbol=STOCK, side="BUY", quantity=n + 1)
            with acting_as(trader):
                await self.client.send(PlaceOrder(ticket=ticket), f"round-{number}")

        await asyncio.gather(*(buy(n, trader) for n, trader in enumerate(self.traders)))
        await self.price()

    async def killed(self, how: Point | None, filling: bool, number: int, delay: float) -> None:
        assert self.process is not None
        if how is not None:
            await self.crash_at(how, filling)
        playing = asyncio.create_task(self.round(number))
        if how is None:
            await asyncio.sleep(delay)
            os.kill(self.process.pid, signal.SIGKILL)
        with contextlib.suppress(httpx.HTTPError, ApiError, AssertionError):
            await playing
            for _ in range(200):  # the relay may be a moment behind
                await self.http.get("/healthz")
                await asyncio.sleep(0.05)
        await self.dead()


async def test_kills_with_several_accounts_mix_and_lose_nothing(
    engine: AsyncEngine,
    redis_server: Any,
    tmp_path: Path,
    request: pytest.FixtureRequest,
    capsys: pytest.CaptureFixture[str],
) -> None:
    kills, seed = request.config.getoption("--kills"), request.config.getoption("--seed")
    rng = random.Random(seed)  # noqa: S311 - the same kills on every run
    company = Company(engine, tmp_path, redis_server.url)
    await company.open_accounts()
    try:
        await company.begin()
        for number in range(kills):
            how, filling = HOWS[number % len(HOWS)]
            await company.killed(how, filling, number, rng.random() * 0.06)
            await company.begin()
            await company.round(number)  # the same orders with the same keys
        await check(company, kills)
    finally:
        company.end()
        await company.market.close()
    with capsys.disabled():
        print(f"\n{TRADERS} traders, {kills} kills with --seed {seed}")


async def check(company: Company, rounds: int) -> None:
    engine = company.engine

    async def at_rest() -> bool:
        waiting = "SELECT count(*) FROM orders WHERE state <> 'FILLED'"
        unsent = "SELECT count(*) FROM outbox WHERE published_at IS NULL"
        return not await one(engine, waiting) and not await one(engine, unsent)

    await until(at_rest, 30)
    for n in range(TRADERS):
        account = account_id_of("default", "synthetic", f"{n:012x}")
        orders = await rows(
            engine,
            "SELECT o.idempotency_key, o.quantity, f.price, f.charges FROM orders o "  # noqa: S608
            f"JOIN fills f ON f.order_id = o.id WHERE o.account_id = '{account}'",
        )
        assert sorted(o[0] for o in orders) == sorted(f"round-{r}" for r in range(rounds))
        assert {o[1] for o in orders} == {n + 1}, "an order of somebody else"
        cash = Decimal(1_000_000) - sum(o[1] * o[2] + o[3] for o in orders)
        ((state,),) = await rows(
            engine,
            f"SELECT state FROM paper_accounts WHERE id = '{account}'",  # noqa: S608
        )
        assert Decimal(state["cash"]) == cash
        assert state["positions"][STOCK]["quantity"] == rounds * (n + 1)
        assert state["trading_state"]["state"] == "ACTIVE"
        numbers = await rows(
            engine,
            "SELECT count(*), max((payload->>'sequence')::int) FROM outbox "  # noqa: S608
            f"WHERE payload->>'account_id' = '{account}'",
        )
        assert tuple(numbers[0]) == (state["events_made"],) * 2, "an event was lost"
        async with create_sessions(engine)() as session:
            assert (await examine(session, account)).differences == ()
    assert await one(engine, "SELECT count(*) FROM accounts") == TRADERS + 1
