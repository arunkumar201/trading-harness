"""Save first, then send: what is in the database after a crash, and with a store missing.

uv run --all-packages pytest apps/api -k "repository or relay" -m integration
"""

# ruff: noqa: S608 - only our own constants and ids go into the SQL here
from __future__ import annotations

import asyncio
import os
import re
import signal
import socket
import subprocess
import sys
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from api_support import until
from harness.domain import InstrumentId, Price, Quality, Quantity, Quote
from harness.events import parse
from harness.market import SyntheticProvider
from harness.paper import OrderTicket
from harness_api.audit import Audit
from harness_api.context import Caller, set_caller
from harness_api.core.commands import CancelOrder, CoreClient, PlaceOrder, SetTradingState
from harness_api.core.points import POINTS, Point
from harness_api.core.repository import Repository
from harness_api.db import create_engine, create_sessions, migrate
from harness_api.http import ApiError
from harness_api.paper import PaperService
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.integration

SECRET = "test-only-" + "x" * 32
CLOSES = date(2026, 12, 17)
START = datetime(2026, 12, 18, 4, 0, tzinfo=UTC)  # a Friday, 09:30 in India
STOCK = "ZELQORA"
PRICE = Decimal("106.15")
PERSON = Caller("session", session="abc", fresh=True)


@pytest.fixture
async def engine(postgres_server: str) -> AsyncIterator[AsyncEngine]:
    engine = await empty(postgres_server)
    yield engine
    await engine.dispose()


async def empty(url: str) -> AsyncEngine:
    engine = create_engine(url)
    async with engine.begin() as connection:
        await connection.execute(text("DROP SCHEMA public CASCADE"))
        await connection.execute(text("CREATE SCHEMA public"))
    await migrate(engine)
    return engine


async def rows(engine: AsyncEngine, query: str) -> list[Any]:
    async with engine.connect() as connection:
        return list((await connection.execute(text(query))).all())


async def one(engine: AsyncEngine, query: str) -> Any:
    return (await rows(engine, query))[0][0]


class ReplayedCore:
    """The process in ``replay_core.py``, and the trades that it is sent."""

    def __init__(self, url: str, folder: Path, redis_url: str = "") -> None:
        self.now, self.number, self.runs = START, 0, 0
        self._url, self._folder, self._redis = url, folder, redis_url
        self.process: subprocess.Popen[bytes] | None = None

    async def start(self) -> None:
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        self.runs += 1
        self.log = self._folder / f"core-{self.runs}.log"
        env = os.environ | {
            "DATABASE_URL": self._url,
            "REDIS_URL": self._redis,
            "CORE_SECRET": SECRET,
            "CORE_PORT": str(port),
            "CORE_LEASE_SECONDS": "3",
            "REPLAY_NOW": self.now.isoformat(),
            "REPLAY_CLOSES": CLOSES.isoformat(),
        }
        with self.log.open("wb") as out:
            self.process = subprocess.Popen(  # noqa: S603, ASYNC220 - our own file, and a quick start
                [sys.executable, str(Path(__file__).with_name("replay_core.py"))],
                env=env,
                cwd=self._folder,
                stdout=out,
                stderr=subprocess.STDOUT,
            )
        self.http = httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=30)
        self.client = CoreClient(f"http://127.0.0.1:{port}", SECRET)

        async def ready() -> bool:
            assert self.process is not None
            assert self.process.poll() is None, self.log.read_text()
            try:
                return (await self.http.get("/readyz")).status_code == 200
            except httpx.TransportError:
                return False

        await until(ready, 30)

    async def trade(self, quantity: int, price: Decimal = PRICE) -> None:
        self.now += timedelta(seconds=2)
        self.number += 1
        await self.send(self.last(quantity, price))

    def last(self, quantity: int, price: Decimal = PRICE) -> dict[str, Any]:
        quote = Quote(
            instrument_id=InstrumentId.of(STOCK),
            last=Price(price),
            exchange_ts=self.now,
            received_ts=self.now,
            sequence=self.number,
            provider="sample",
            quality=Quality.SIMULATED,
        )
        return {"quote": quote.model_dump(mode="json"), "quantity": Quantity(quantity)}

    async def send(self, *trades: dict[str, Any]) -> None:
        (await self.http.post("/test/trades", json=list(trades))).raise_for_status()

    async def place(self, key: str, quantity: int = 10, side: str = "BUY") -> Any:
        ticket = OrderTicket(symbol=STOCK, side=side, quantity=quantity)  # type: ignore[arg-type]
        return await self.client.send(PlaceOrder(ticket=ticket), key)

    async def crash_at(self, point: Point) -> None:
        (await self.http.post(f"/test/crash/{point}")).raise_for_status()

    async def dead(self) -> None:
        assert self.process is not None
        assert await asyncio.to_thread(self.process.wait, 20) == -signal.SIGKILL
        await self.http.aclose()
        await self.client.close()

    def end(self) -> None:
        if self.process is not None:
            self.process.kill()
            self.process.wait(10)


@pytest.fixture
def replayed(tmp_path: Path) -> Iterator[Any]:
    set_caller(PERSON)
    started: list[ReplayedCore] = []

    def make(url: str, redis_url: str = "") -> ReplayedCore:
        started.append(ReplayedCore(url, tmp_path, redis_url))
        return started[-1]

    yield make
    for core in started:
        core.end()


async def check_the_books(engine: AsyncEngine) -> None:
    """Whatever happened, the rows agree with each other and with the saved account."""
    unbalanced = "SELECT entry_id FROM ledger_lines GROUP BY entry_id HAVING sum(amount) <> 0"
    assert await rows(engine, unbalanced) == []
    wrong_orders = """
        SELECT o.id FROM orders o LEFT JOIN fills f ON f.order_id = o.id
        GROUP BY o.id HAVING o.filled_quantity <> coalesce(sum(f.quantity), 0)
    """
    assert await rows(engine, wrong_orders) == []
    cash = "SELECT sum(amount) FROM ledger_lines WHERE ledger_account = 'cash'"
    saved = "SELECT (state->>'cash')::numeric FROM paper_accounts"
    assert await one(engine, cash) == await one(engine, saved)
    held = """
        SELECT coalesce(sum(CASE o.side WHEN 'BUY' THEN f.quantity ELSE -f.quantity END), 0)
        FROM fills f JOIN orders o ON o.id = f.order_id
    """
    stored = "SELECT coalesce(sum(quantity), 0) FROM positions"
    assert await one(engine, held) == await one(engine, stored)
    match = "SELECT a.version = p.version FROM accounts a JOIN paper_accounts p ON p.id = a.id"
    assert await one(engine, match)


# --- what is written -------------------------------------------------------------------------


async def test_repository_writes_each_step_of_an_order(replayed: Any, engine: AsyncEngine) -> None:
    core = replayed(engine.url.render_as_string(hide_password=False))
    await core.start()
    await core.trade(1)
    order_id = (await core.place("one"))["id"]
    await core.trade(4)
    await core.trade(100)
    steps = f"SELECT sequence, type FROM order_events WHERE order_id = '{order_id}' ORDER BY 1"
    assert [tuple(r) for r in await rows(engine, steps)] == [
        (1, "OrderSubmitted"),
        (2, "OrderAccepted"),
        (3, "OrderFilled"),
        (4, "OrderFilled"),
    ]
    order = (await rows(engine, "SELECT state, filled_quantity, idempotency_key FROM orders"))[0]
    assert tuple(order) == ("FILLED", 10, "one")
    fills = await rows(engine, "SELECT id, quantity FROM fills ORDER BY id")
    assert [tuple(r) for r in fills] == [(f"{order_id}:0", 4), (f"{order_id}:4", 6)]
    entries = "SELECT sequence, kind FROM ledger_entries ORDER BY sequence"
    assert [tuple(r) for r in await rows(engine, entries)] == [
        (0, "OPENING"),
        (1, "FILL"),
        (2, "FILL"),
    ]
    # Each step was saved by itself: the order was SUBMITTED in the database before it went out.
    saves = "SELECT count(DISTINCT account_version) FROM domain_events WHERE payload ? 'order'"
    assert await one(engine, saves) == 4
    await check_the_books(engine)

    # A repeated key gives the first order, also when the account has forgotten it.
    async with engine.begin() as connection:
        await connection.execute(
            text("UPDATE paper_accounts SET state = jsonb_set(state, '{orders}', '[]')")
        )
    core.end()
    await core.start()
    assert (await core.place("one"))["id"] == order_id


async def test_repository_takes_over_an_account_and_what_others_saved(engine: AsyncEngine) -> None:
    """An account from before the order tables, and one that the API goes on writing beside it."""
    set_caller(PERSON)
    sessions, provider = create_sessions(engine), SyntheticProvider(end=CLOSES)

    def service() -> PaperService:
        return PaperService(sessions, provider, Audit("test"), clock=lambda: START)

    api, core = service(), service()
    await api.recover()
    ticket = OrderTicket(symbol=STOCK, side="BUY", quantity=5)
    await api.place(ticket)
    provider._end = date(2026, 12, 18)
    await api.snapshot()  # filled at the next close
    waiting = await api.place(ticket)

    core.repository = Repository(core.account_id)
    await core.recover()
    await core.cancel(waiting.id)
    kinds = await rows(engine, "SELECT sequence, kind, shares FROM ledger_entries ORDER BY 1")
    assert [tuple(r) for r in kinds] == [(0, "OPENING", 5), (1, "OPENING", 0)]
    assert await one(engine, "SELECT state FROM orders") == "CANCELED"
    assert await one(engine, "SELECT quantity FROM positions") == 5

    mine = await api.place(ticket)
    provider._end = date(2026, 12, 21)
    await api.snapshot()
    await core.place(ticket)
    assert await one(engine, f"SELECT state FROM orders WHERE id = '{mine.id}'") == "FILLED"
    assert await one(engine, "SELECT quantity FROM positions") == 10
    assert await one(engine, "SELECT sum(amount) FROM ledger_lines") == 0
    versions = "SELECT a.version, p.version FROM accounts a JOIN paper_accounts p ON p.id = a.id"
    core_version, account_version = (await rows(engine, versions))[0]
    assert core_version == account_version


# --- a kill at each point ---------------------------------------------------------------------


@pytest.mark.parametrize("point", POINTS)
async def test_repository_and_relay_survive_a_kill(
    replayed: Any, engine: AsyncEngine, redis_server: Any, point: Point
) -> None:
    core = replayed(engine.url.render_as_string(hide_password=False), redis_server.url)
    await core.start()
    await core.trade(1)
    await core.place("first")
    await everything_arrived(engine, redis_server.url)  # so that the kill comes with the next step
    if point == "after_submit":  # an order is on its way
        await core.crash_at(point)
        with pytest.raises(ApiError) as cut:
            await core.place("second")
        assert cut.value.code == "outcome_unknown"
    else:  # half of an order fills
        await core.crash_at(point)
        with pytest.raises(httpx.TransportError):
            for _ in range(3):
                await core.trade(5)
                await asyncio.sleep(1.5)
    await core.dead()
    saved = {tuple(r) for r in await rows(engine, "SELECT id, quantity FROM fills")}
    if point == "before_commit":
        assert saved == set()
    elif point != "after_submit":
        assert len(saved) >= 1
    await check_the_books(engine)

    await core.start()
    after = {tuple(r) for r in await rows(engine, "SELECT id, quantity FROM fills")}
    assert after == saved  # nothing lost, nothing added
    await core.send(core.last(5))  # the last trade again, as a feed does after a reconnect
    for _ in range(3):
        await core.trade(100)
    assert (await core.place("first"))["status"] == "COMPLETE"
    total = await one(engine, "SELECT sum(f.quantity) FROM fills f JOIN orders o ON "
                              "o.id = f.order_id WHERE o.idempotency_key = 'first'")  # fmt: skip
    assert total == 10
    if point == "after_submit":
        # Its answer was lost, so it is settled and never sent again, also for the same key.
        again = await core.place("second")
        assert (again["status"], again["reason_code"]) == ("REJECTED", "NOT_SENT")
        kinds = "SELECT type FROM order_events e JOIN orders o ON o.id = e.order_id WHERE "
        steps = await rows(engine, kinds + "o.idempotency_key = 'second' ORDER BY sequence")
        assert [r[0] for r in steps] == ["OrderSubmitted", "OrderUnknown", "OrderRejected"]
    await check_the_books(engine)
    await everything_arrived(engine, redis_server.url)


async def everything_arrived(engine: AsyncEngine, redis_url: str) -> None:
    async def sent() -> bool:
        return await one(engine, "SELECT count(*) FROM outbox WHERE published_at IS NULL") == 0

    await until(sent, 40)
    redis = Redis.from_url(redis_url)
    events = [parse(f[b"data"]) for _, f in await redis.xrange("harness:bus:orders")]
    await redis.aclose()
    # A repeat is allowed and has the same id. Without the repeats: all of them, in order.
    unique = list(dict.fromkeys(str(event.event_id) for event in events))
    assert unique == [r[0] for r in await rows(engine, "SELECT id FROM domain_events ORDER BY seq")]
    numbers = {event.sequence for event in events}
    assert numbers == set(range(1, len(unique) + 1))


# --- a store that is away ---------------------------------------------------------------------


def lag(metrics: str) -> float:
    found = re.search(r"^outbox_lag_seconds (\S+)$", metrics, re.M)
    assert found is not None
    return float(found[1])


async def test_relay_sends_what_was_saved_while_redis_was_off(
    replayed: Any, engine: AsyncEngine, redis_server: Any
) -> None:
    core = replayed(engine.url.render_as_string(hide_password=False), redis_server.url)
    await core.start()
    await core.trade(1)
    try:
        await asyncio.to_thread(redis_server.stop)
        assert (await core.place("one"))["status"] == "OPEN"
        await core.trade(100)
        assert (await core.place("one"))["status"] == "COMPLETE"
        await check_the_books(engine)

        async def late() -> bool:
            return lag((await core.http.get("/metrics")).text) > 1

        await until(late, 20)
    finally:
        await asyncio.to_thread(redis_server.start)
        await asyncio.to_thread(redis_server.wait)
    await everything_arrived(engine, redis_server.url)

    async def on_time() -> bool:
        return lag((await core.http.get("/metrics")).text) == 0

    await until(on_time, 20)


async def test_repository_without_postgres_refuses_orders(replayed: Any, own_postgres: Any) -> None:
    engine = await empty(own_postgres.url)
    core = replayed(own_postgres.url)
    await core.start()
    await core.trade(1)
    await core.place("one")
    await asyncio.to_thread(own_postgres.stop)
    with pytest.raises(httpx.HTTPStatusError):
        await core.trade(4)  # it can't be saved, and must not be forgotten either
    # At once, and still so when the lease has run out.
    for key in ("two", "three"):
        with pytest.raises(ApiError) as refused:
            await core.place(key)
        assert (refused.value.status, refused.value.code) == (503, "unavailable")
        assert "database" in refused.value.message.lower()
        await asyncio.sleep(2.5)

    await asyncio.to_thread(own_postgres.start)
    await asyncio.to_thread(own_postgres.wait)
    # The lease ran out meanwhile, so this process ends and the next one takes over.
    assert core.process is not None
    assert await asyncio.to_thread(core.process.wait, 30) == 1
    await core.start()
    await core.trade(100)
    keys = await rows(engine, "SELECT idempotency_key, state FROM orders ORDER BY created_at")
    assert [tuple(r) for r in keys] == [("one", "FILLED")]
    assert (await core.place("four"))["status"] == "OPEN"
    await check_the_books(engine)
    await engine.dispose()


async def test_repository_keeps_a_fill_through_a_short_outage(
    replayed: Any, engine: AsyncEngine
) -> None:
    core = replayed(engine.url.render_as_string(hide_password=False))
    await core.start()
    await core.trade(1)
    await core.place("one")
    async with engine.connect() as holder:
        # Held longer than a save may take, but the lease lives on.
        await holder.execute(text("SELECT 1 FROM paper_accounts FOR UPDATE"))
        with pytest.raises(httpx.HTTPStatusError):
            await core.trade(4)
        await holder.rollback()
    await core.trade(0)  # no shares: only a reason to look again
    assert [tuple(r) for r in await rows(engine, "SELECT quantity FROM fills")] == [(4,)]
    await core.trade(100)
    await check_the_books(engine)


async def test_repository_stopping_trading_takes_orders_back_from_the_market(
    replayed: Any, engine: AsyncEngine
) -> None:
    core = replayed(engine.url.render_as_string(hide_password=False))
    await core.start()
    await core.trade(1)
    first = await core.place("one")
    second = await core.place("two")
    await core.client.send(CancelOrder(order_id=first["id"]))
    await core.client.send(SetTradingState(state="HALTED", reason="stop"))
    await core.trade(100)
    states = await rows(engine, "SELECT id, state FROM orders")
    assert {tuple(r) for r in states} == {(first["id"], "CANCELED"), (second["id"], "CANCELED")}
    assert await rows(engine, "SELECT id FROM fills") == []
    await check_the_books(engine)
