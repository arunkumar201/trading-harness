"""Runs ``replay_core.py`` for a test: starts it, trades with it, kills it and checks its rows."""

from __future__ import annotations

import asyncio
import os
import signal
import socket
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
from api_support import until
from harness.domain import InstrumentId, Price, Quality, Quantity, Quote
from harness.paper import OrderTicket
from harness_api.context import Caller, Role
from harness_api.core.commands import CoreClient, PlaceOrder
from harness_api.core.points import Point
from harness_api.db import create_engine, migrate
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

SECRET = "test-only-" + "x" * 32
CLOSES = date(2026, 12, 17)
START = datetime(2026, 12, 18, 4, 0, tzinfo=UTC)  # a Friday, 09:30 in India
STOCK = "ZELQORA"
PRICE = Decimal("106.15")
PERSON = Caller("session", role=Role.ADMIN, session="abc", fresh=True)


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

    entry = Path(__file__).with_name("replay_core.py")

    def __init__(self, url: str, folder: Path, redis_url: str = "") -> None:
        self.now, self.number, self.runs = START, 0, 0
        self._url, self._folder, self._redis = url, folder, redis_url
        self.process: subprocess.Popen[bytes] | None = None
        self.newest: dict[str, Any] | None = None

    def environment(self) -> dict[str, str]:
        """Settings that only this process gets."""
        return {}

    async def feed(self) -> None:
        """Called while a start waits for prices. Sends the newest one again."""
        if self.newest is not None:
            await self.send(self.newest)

    async def start(self, *, price_wait: float = 30, feed: bool = True) -> None:
        """Until it is ready. ``feed`` is whether prices go on meanwhile."""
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
            "REPLAY_PRICE_WAIT": str(price_wait),
            **self.environment(),
        }
        with self.log.open("wb") as out:
            self.process = subprocess.Popen(  # noqa: S603, ASYNC220 - our own file, and a quick start
                [sys.executable, str(self.entry)],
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
                reply = await self.http.get("/readyz")
                if feed and reply.json()["state"] == "recovering":
                    await self.feed()
                return reply.status_code == 200
            except httpx.TransportError:
                return False

        await until(ready, 30)

    async def trade(self, quantity: int, price: Decimal = PRICE) -> None:
        self.now += timedelta(seconds=2)
        self.number += 1
        self.newest = self.last(quantity, price)
        await self.send(self.newest)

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

    async def crash_at(self, point: Point, filling: bool = False) -> None:
        """``filling``: only when the point is reached while orders are being filled."""
        params = {"filling": filling}
        (await self.http.post(f"/test/crash/{point}", params=params)).raise_for_status()

    async def dead(self) -> None:
        assert self.process is not None
        assert await asyncio.to_thread(self.process.wait, 20) == -signal.SIGKILL
        await self.http.aclose()
        await self.client.close()

    def end(self) -> None:
        if self.process is not None:
            self.process.kill()
            self.process.wait(10)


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
