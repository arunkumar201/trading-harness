"""Orders that fill during the day in the real ``core`` process, on prices sent over Redis.

What a fill may never do: use a price that was known when the order was placed or one that is marked
old or doubtful, happen after the stop button, or happen twice because ``core`` was killed.
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from api_support import until
from core_support import PERSON, STOCK, ReplayedCore, check_the_books, one, rows
from day_fills import Market
from harness.paper import OrderTicket
from harness_api.context import set_caller
from harness_api.core.commands import PlaceOrder, SetTradingState
from harness_api.core.points import Point
from harness_api.http import ApiError
from harness_market import Phase, Quality
from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.integration

FILLS = "SELECT order_id, price FROM fills"
STATES = "SELECT id, state FROM orders"
UNSENT = "SELECT count(*) FROM outbox WHERE published_at IS NULL"


class DayCore(ReplayedCore):
    """``core`` with ``PRACTICE_FILLS``, and the market process that the test plays."""

    def __init__(self, engine: AsyncEngine, folder: Path, redis_url: str) -> None:
        super().__init__(engine.url.render_as_string(hide_password=False), folder, redis_url)
        self.market = Market(redis_url)

    def environment(self) -> dict[str, str]:
        return {"REPLAY_FILLS": "day"}

    async def price(
        self, price: str, *, age: timedelta = timedelta(), stale: bool = False, **marks: Any
    ) -> None:
        """Two seconds pass, a price comes, and ``core`` looks."""
        self.now += timedelta(seconds=2)
        self.market.price(STOCK, Decimal(price), self.now - age, **marks)
        await self.market.publish(self.http, self.now, stale=[STOCK] if stale else [])

    async def table_again(self) -> None:
        """As the market process does every two seconds, also when no price changed."""
        self.now += timedelta(seconds=2)
        await self.market.publish(self.http, self.now)

    async def limit(self, key: str, price: str) -> Any:
        ticket = OrderTicket(
            symbol=STOCK, side="BUY", quantity=10, order_type="LIMIT", price=Decimal(price)
        )
        return await self.client.send(PlaceOrder(ticket=ticket), key)


@pytest.fixture
async def core(engine: AsyncEngine, redis_server: Any, tmp_path: Path) -> AsyncIterator[DayCore]:
    set_caller(PERSON)
    made = DayCore(engine, tmp_path, redis_server.url)
    try:
        await made.start(feed=False)
        await made.price("106.15")  # known to everybody before any order
        yield made
    finally:
        made.end()
        await made.market.close()


async def test_an_order_fills_only_at_a_price_that_came_after_it(
    core: DayCore, engine: AsyncEngine
) -> None:
    market = await core.place("a")
    limit = await core.limit("b", "110")  # the known price would fill it
    for _ in range(3):
        await core.table_again()
    assert await rows(engine, FILLS) == []

    await core.price("107.00")
    # A market order pays 5 bps more, up to the next tick. A limit order pays the price.
    assert dict(map(tuple, await rows(engine, FILLS))) == {
        market["id"]: Decimal("107.10"),
        limit["id"]: Decimal("107.00"),
    }
    await core.price("101.00")  # and only once
    assert len(await rows(engine, FILLS)) == 2
    await check_the_books(engine)


async def test_a_price_marked_old_or_doubtful_fills_nothing(
    core: DayCore, engine: AsyncEngine
) -> None:
    order = await core.place("a")
    marked: dict[str, dict[str, Any]] = {
        "doubtful": {"quality": Quality.SUSPECT},
        "listed as old": {"stale": True},
        "not a sample price": {"flags": frozenset()},
        "before the open": {"phase": Phase.PRE_OPEN},
    }
    for why, mark in marked.items():
        await core.price("104.00", **mark)
        assert await rows(engine, FILLS) == [], why
    # A gap: a price from after the order, but too old by the time it is looked at.
    core.now += timedelta(seconds=60)
    await core.price("104.00", age=timedelta(seconds=40))
    assert await rows(engine, FILLS) == [], "older than 30 seconds"

    await core.price("105.00")
    assert list(map(tuple, await rows(engine, FILLS))) == [(order["id"], Decimal("105.10"))]


@pytest.mark.parametrize("how", ["command", "command, then killed", "file", "file while down"])
async def test_the_stop_button_prevents_every_fill_not_yet_happened(
    how: str, core: DayCore, engine: AsyncEngine, tmp_path: Path
) -> None:
    await core.place("a")
    await core.limit("b", "105")
    stop = SetTradingState(state="HALTED", reason="Lunch")
    halt = tmp_path / "data" / "run" / "HALT"  # what scripts/halt.sh leaves
    if how == "command":
        await core.client.send(stop)
    elif how == "command, then killed":
        await core.crash_at("after_commit")
        with contextlib.suppress(ApiError):  # saved, and core died before it could say so
            await core.client.send(stop)
        await core.dead()
        await core.start(feed=False)
    elif how == "file":
        halt.write_text("Lunch")  # the prices below come at once, before core's own check
    else:
        assert core.process is not None
        core.process.kill()
        await core.dead()
        halt.write_text("Lunch")
        await core.start(feed=False)

    for price in ("104.00", "103.00"):
        await core.price(price)
    assert await rows(engine, FILLS) == []
    assert {state for _, state in await rows(engine, STATES)} == {"CANCELED"}
    state = "SELECT state->'trading_state'->>'state' FROM paper_accounts"
    assert await one(engine, state) == "HALTED"
    await check_the_books(engine)


@pytest.mark.parametrize("point", ["before_commit", "after_commit", "before_publish",
                                   "after_publish"])  # fmt: skip
async def test_killed_at_each_step_of_a_fill_it_fills_once(
    point: Point, core: DayCore, engine: AsyncEngine
) -> None:
    order = await core.place("a")

    async def sent() -> bool:  # so that the publish points are reached by the fill only
        return not await one(engine, UNSENT)

    await until(sent)
    await core.crash_at(point, filling=point.endswith("commit"))
    with contextlib.suppress(httpx.TransportError):
        await core.price("105.00")
    await core.dead()
    assert len(await rows(engine, FILLS)) == (0 if point == "before_commit" else 1)

    await core.start(feed=False)
    await core.price("105.00")
    await core.price("104.00")
    assert list(map(tuple, await rows(engine, FILLS))) == [(order["id"], Decimal("105.10"))]
    assert [tuple(r) for r in await rows(engine, STATES)] == [(order["id"], "FILLED")]
    assert (await core.place("a"))["id"] == order["id"]
    await until(sent)
    made = "SELECT (state->>'events_made')::int FROM paper_accounts"
    assert await one(engine, "SELECT count(*) FROM outbox") == await one(engine, made)
    await check_the_books(engine)
