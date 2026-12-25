"""The core process: one writer per account. The tests marked integration need PostgreSQL."""

from __future__ import annotations

import asyncio
import os
import signal
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from api_support import until
from harness.paper import OrderTicket
from harness.risk import RiskLimits
from harness_api.context import Caller, Role, set_caller
from harness_api.core.commands import (
    QUEUE_SIZE,
    CancelOrder,
    CommandLoop,
    CoreClient,
    PlaceOrder,
    Request,
    Sender,
    SetLimits,
    SetTradingState,
)
from harness_api.core.lease import Lease, LeaseLost
from harness_api.db import create_sessions
from harness_api.http import ApiError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

SECRET = "test-only-" + "x" * 32
TICKET = OrderTicket(symbol="ZELQORA", side="BUY", quantity=1)
PERSON = Caller("session", role=Role.ADMIN, session="abc", fresh=True)


def request(order_id: str) -> Request:
    return Request(command=CancelOrder(order_id=order_id), sender=Sender(kind="local"))


async def test_core_runs_commands_in_the_order_they_arrive() -> None:
    ran = []

    async def handle(given: Request) -> str:
        order_id = given.command.order_id  # type: ignore[union-attr]
        await asyncio.sleep(0.03 if order_id == "1" else 0)  # a slow first one
        ran.append(order_id)
        return order_id

    loop = CommandLoop(handle, lambda: True)
    worker = asyncio.create_task(loop.run())
    assert await asyncio.gather(*(loop.submit(request(str(i))) for i in (1, 2, 3))) == [
        "1",
        "2",
        "3",
    ]
    assert ran == ["1", "2", "3"]
    loop.stop()
    await worker


async def test_core_takes_no_orders_without_the_lease() -> None:
    async def handle(_: Request) -> None:
        raise AssertionError("it must not run")

    loop = CommandLoop(handle, lambda: False)
    with pytest.raises(ApiError) as refused:
        await loop.submit(request("1"))
    assert refused.value.code == "not_writer"


async def test_core_takes_a_stop_when_too_many_commands_wait() -> None:
    ran: list[str] = []
    go = asyncio.Event()

    async def handle(given: Request) -> None:
        await go.wait()
        ran.append(given.command.type)

    def state(to: Any) -> Request:
        command = SetTradingState(state=to, reason="too fast")
        return Request(command=command, sender=Sender(kind="local"))

    loop = CommandLoop(handle, lambda: True)
    waiting = [asyncio.create_task(loop.submit(request(str(i)))) for i in range(QUEUE_SIZE)]
    await asyncio.sleep(0)
    for full in (request("one more"), state("REDUCING"), state("ACTIVE")):
        with pytest.raises(ApiError) as refused:
            await loop.submit(full)
        assert (refused.value.status, refused.value.code) == (503, "unavailable")
    stop = asyncio.create_task(loop.submit(state("HALTED")))
    await asyncio.sleep(0)
    assert not stop.done()  # accepted, and it waits its turn
    go.set()
    worker = asyncio.create_task(loop.run())
    await asyncio.gather(*waiting, stop)
    assert ran == ["CancelOrder"] * QUEUE_SIZE + ["SetTradingState"]
    loop.stop()
    await worker


async def scalar(engine: AsyncEngine, query: str) -> Any:
    async with engine.connect() as connection:
        return await connection.scalar(text(query))


@pytest.mark.integration
async def test_core_lease_is_exclusive_and_its_token_only_rises(engine: AsyncEngine) -> None:
    now = [0.0]
    sessions = create_sessions(engine)
    first = Lease(sessions, "a", "first", clock=lambda: now[0])
    second = Lease(sessions, "a", "second")
    assert await first.try_take()
    assert not await second.try_take()
    now[0] = 9.9
    assert first.holds()
    now[0] = 10.0  # the renewal due at 5 s was missed, and the expiry at 15 s is still ahead
    assert not first.holds()
    await first.release()
    assert await second.try_take()
    assert (second.token, first.holds()) == (2, False)
    async with engine.begin() as connection:
        await connection.execute(text("UPDATE account_leases SET expires_at = now()"))
    with pytest.raises(LeaseLost):  # expired, even before anyone else takes it
        async with sessions.begin() as session:
            await second.fence(session)


class Process:
    def __init__(
        self, database_url: str, folder: Path, name: str, prices: Path | None = None
    ) -> None:
        """``prices``: run the app's own ``core`` on the real prices stored there."""
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.log = folder / f"{name}.log"
        env = os.environ | {
            "DATABASE_URL": database_url,
            "CORE_SECRET": SECRET,
            "CORE_PORT": str(port),
            "CORE_LEASE_SECONDS": "3",
        }
        entry = [str(Path(__file__).with_name("sample_core.py"))]
        if prices is not None:
            entry = ["-m", "harness_api.core"]
            env |= {"MARKET_PROVIDER": "bhavcopy", "MARKET_DATA_DIR": str(prices)}
        with self.log.open("wb") as out:
            self.process = subprocess.Popen(  # noqa: S603 - our own file
                [sys.executable, *entry],
                env=env,
                cwd=folder,
                stdout=out,
                stderr=subprocess.STDOUT,
            )

    async def answers(self, path: str) -> int:
        try:
            async with httpx.AsyncClient() as http:
                return (await http.get(self.url + path)).status_code
        except httpx.TransportError:
            return 0

    async def up(self, path: str = "/readyz") -> None:
        async def yes() -> bool:
            assert self.process.poll() is None, self.log.read_text()
            return await self.answers(path) == 200

        await until(yes, 30)


@pytest.fixture
def start(postgres_server: str, tmp_path: Path, engine: AsyncEngine) -> Iterator[Any]:
    started: list[Process] = []

    def one(name: str, prices: Path | None = None) -> Process:
        started.append(Process(postgres_server, tmp_path, name, prices))
        return started[-1]

    yield one
    for each in started:
        each.process.kill()  # also ends a stopped one
        each.process.wait(10)


@pytest.mark.integration
async def test_core_starts_and_takes_a_stop_before_any_price_is_loaded(
    start: Any, tmp_path: Path
) -> None:
    core = start("fresh", tmp_path / "market")
    await core.up()
    set_caller(PERSON)
    stop = SetTradingState(state="HALTED", reason="stop")
    stopped = await CoreClient(core.url, SECRET).send(stop)
    assert stopped["trading_state"] == "HALTED"


@pytest.mark.integration
async def test_core_has_one_writer_and_refuses_the_one_that_was_paused(
    start: Any, engine: AsyncEngine
) -> None:
    orders = "SELECT count(*) FROM paper_orders"
    token = "SELECT fencing_token FROM account_leases"
    set_caller(PERSON)
    first = start("first")
    await first.up()
    second = start("second")
    await second.up("/healthz")
    to_first, to_second = CoreClient(first.url, SECRET), CoreClient(second.url, SECRET)

    # The second one waits and takes no orders.
    with pytest.raises(ApiError) as refused:
        await to_second.send(PlaceOrder(ticket=TICKET), "one")
    assert refused.value.code == "not_writer"
    assert await second.answers("/readyz") == 503
    assert (await scalar(engine, orders), await scalar(engine, token)) == (0, 1)

    # The first one takes them, and a repeat with the same key places nothing new.
    placed = await to_first.send(PlaceOrder(ticket=TICKET), "one")
    again = await to_first.send(PlaceOrder(ticket=TICKET), "one")
    assert (again["id"], await scalar(engine, orders)) == (placed["id"], 1)

    # Hold its next write in PostgreSQL, pause it there for longer than the expiry, and wake it.
    async with engine.connect() as holder:
        await holder.execute(text("SELECT 1 FROM paper_accounts FOR UPDATE"))
        late = asyncio.create_task(to_first.send(PlaceOrder(ticket=TICKET), "late"))

        async def blocked() -> bool:
            waiting = "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"
            return bool(await scalar(engine, waiting))

        await until(blocked)
        os.kill(first.process.pid, signal.SIGSTOP)

        async def taken_over() -> bool:
            return await scalar(engine, token) == 2

        await until(taken_over)
        os.kill(first.process.pid, signal.SIGCONT)
        await holder.rollback()

    with pytest.raises(ApiError) as lost:
        await late
    assert lost.value.code == "not_writer"
    assert await asyncio.to_thread(first.process.wait, 10) == 1
    assert "lease_lost" in first.log.read_text()
    assert await scalar(engine, orders) == 1  # the late order was not saved

    await second.up()
    await to_second.send(PlaceOrder(ticket=TICKET), "two")
    assert await scalar(engine, orders) == 2
    second.process.terminate()
    assert await asyncio.to_thread(second.process.wait, 30) == 0
    assert await scalar(engine, "SELECT expires_at <= clock_timestamp() FROM account_leases")
    await to_first.close()
    await to_second.close()


@pytest.mark.integration
async def test_core_limits_and_trading_state_take_a_person(start: Any, engine: AsyncEngine) -> None:
    core = start("only")
    await core.up()
    client = CoreClient(core.url, SECRET)
    lower = SetLimits(limits=RiskLimits(max_quantity=10), reason="smaller")

    set_caller(Caller("token"))
    with pytest.raises(ApiError) as refused:
        await client.send(lower)
    assert refused.value.status == 403
    await client.send(SetTradingState(state="HALTED", reason="stop"))  # anyone may stop
    with pytest.raises(ApiError) as refused:
        await client.send(SetTradingState(state="ACTIVE", reason="go"))
    assert refused.value.status == 403
    with pytest.raises(ApiError) as unknown:
        await client.send(CancelOrder(order_id="paper-none"))
    assert unknown.value.status == 404
    denied = await client.send(PlaceOrder(ticket=TICKET), "halted")
    assert denied["reason_code"] == "TRADING_HALTED"

    set_caller(PERSON)
    assert (await client.send(lower))["version"] == 2
    assert (await client.send(lower))["version"] == 2  # a repeat changes nothing
    async with httpx.AsyncClient() as http:
        assert (await http.get(core.url + "/readyz")).json()["limits_version"] == 2
        assert (await http.post(core.url + "/commands", json={})).status_code == 401

    stranger = CoreClient(core.url, "y" * 40)
    with pytest.raises(ApiError) as refused:
        await stranger.send(lower)
    assert refused.value.status == 401
    await stranger.close()
    await client.close()
