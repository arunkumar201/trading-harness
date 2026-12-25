"""Kill core while an account trades in India and in New York, on the clock of each.

A round is one day: both orders are placed at noon in India, the Indian one fills at a price of that
minute, and the US one that night, at the close in New York. Core is killed in one of
the two halves. Afterwards every order was filled once, and the rupees and the dollars are each what
their own fills say. As in ``test_crash.py``, the kills are real and so is the process.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import random
import signal
from collections import Counter
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from api_support import until
from core_support import PERSON, STOCK, ReplayedCore, one, rows
from day_fills import Market
from harness.calendar import IST
from harness.market import SyntheticProvider
from harness.paper import OrderTicket
from harness_api.context import set_caller
from harness_api.core.commands import PlaceOrder, Refresh, SetTradingState
from harness_api.core.points import Point
from harness_api.core.reconcile import examine
from harness_api.db import create_sessions
from harness_api.http import ApiError
from harness_market import MarketCalendar
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.integration

US = "NYSE:HARBYLUX"
HOWS: Sequence[tuple[Point | None, bool]] = (
    ("before_commit", True),
    ("after_commit", True),
    ("before_publish", False),
    ("after_publish", False),
    (None, False),
)
INDIA = MarketCalendar()
LAST = date(2026, 12, 30)


def days(number: int) -> list[date]:
    """The last days of 2026 on which both markets have a session. The US has no charges after."""
    found, day, new_york = [], LAST, MarketCalendar(exchange="NYSE")
    while len(found) < number:
        # The made-up closes leave out the Sunday of Diwali, so they are too old on the day after.
        after_sunday = INDIA.add_sessions(day, -1).weekday() == 6
        if INDIA.session(day) and new_york.session(day) and not after_sunday:
            found.append(day)
        day -= timedelta(days=1)
    return found[::-1]


class Both(ReplayedCore):
    def __init__(self, engine: AsyncEngine, folder: Path, redis_url: str) -> None:
        url = engine.url.render_as_string(hide_password=False)
        super().__init__(url, folder, redis_url)
        self.engine = engine
        self.now = datetime(2026, 1, 1, tzinfo=IST)  # before the first day
        self.market = Market(redis_url)
        bars, _ = SyntheticProvider(end=LAST).bars(STOCK)
        self.closes = {bar.date: Decimal(str(bar.close)) for bar in bars}

    def known(self) -> date:
        """The last day in India with daily prices."""
        return max(day for day in self.closes if day < self.now.astimezone(IST).date())

    def environment(self) -> dict[str, str]:
        return {
            "REPLAY_FILLS": "day",
            "REPLAY_CLOSES": self.known().isoformat(),
            "US_SAMPLE_MARKET": "true",
        }

    def noon(self, day: date) -> None:
        """Noon in India, when that day has begun in New York too. After a kill, a minute later."""
        noon = datetime.combine(day, time(12), IST)
        self.now = max(self.now + timedelta(minutes=1), noon)

    async def price(self) -> None:
        self.now += timedelta(seconds=2)
        self.market.price(STOCK, self.closes[self.known()], self.now)
        await self.market.publish(self.http, self.now)

    async def order(self, key: str, symbol: str, number: int) -> Any:
        """Every third day it sells a share, and else it buys some."""
        side, quantity = ("SELL", 1) if number % 3 == 2 else ("BUY", number % 4 + 1)
        ticket = OrderTicket.model_validate({"symbol": symbol, "side": side, "quantity": quantity})
        return await self.client.send(PlaceOrder(ticket=ticket), key)

    async def by_day(self, number: int) -> None:
        await self.price()
        await self.order(f"us-{number}", US, number)
        await self.order(f"in-{number}", STOCK, number)
        await self.price()

    async def at_night(self, day: date) -> None:
        """Three in the morning in India: New York has closed."""
        night = datetime.combine(day + timedelta(days=1), time(3), IST)
        self.now = max(self.now + timedelta(seconds=2), night)
        await self.market.publish(self.http, self.now)
        await self.client.send(Refresh())  # core does this every 5 seconds, and it books the close

    async def kill_in(self, half: Any, how: Point | None, filling: bool, delay: float) -> None:
        assert self.process is not None
        if how is not None:
            await self.crash_at(how, filling)
        playing = asyncio.create_task(half)
        if how is None:
            await asyncio.sleep(delay)
            os.kill(self.process.pid, signal.SIGKILL)
        with contextlib.suppress(httpx.HTTPError, ApiError, AssertionError):
            await playing
            for _ in range(200):  # the relay may be a moment behind
                await self.http.get("/healthz")
                await asyncio.sleep(0.05)
        await self.dead()

    async def states(self) -> dict[str, str]:
        found = await rows(self.engine, "SELECT idempotency_key, state FROM orders")
        return dict(map(tuple, found))


async def test_kills_with_two_markets_lose_and_double_nothing(
    engine: AsyncEngine,
    redis_server: Any,
    tmp_path: Path,
    request: pytest.FixtureRequest,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kills, seed = request.config.getoption("--kills"), request.config.getoption("--seed")
    rng = random.Random(seed)  # noqa: S311 - the same kills on every run
    monkeypatch.setenv("US_SAMPLE_MARKET", "true")
    set_caller(PERSON)
    async with engine.begin() as connection:
        await connection.execute(text("UPDATE organisations SET us_shares = true"))
    core, sessions, killed = Both(engine, tmp_path, redis_server.url), days(kills + 1), Counter()
    try:
        core.noon(sessions[0])
        await core.start(feed=False)
        for number, day in enumerate(sessions[:-1]):
            how, filling = HOWS[number // 2 % len(HOWS)]
            in_new_york, delay = number % 2 == 1, rng.random() * 0.06
            core.noon(day)
            if in_new_york:
                await core.by_day(number)
                states = await core.states()
                # The Indian one doesn't wait for New York, nor that one for India.
                assert (states[f"in-{number}"], states[f"us-{number}"]) == ("FILLED", "ACCEPTED")
                await core.kill_in(core.at_night(day), how, False, delay)
            else:
                await core.kill_in(core.by_day(number), how, filling, delay)
            killed["New York" if in_new_york else "India"] += 1
            await core.start(feed=False)
            if not in_new_york:
                core.noon(day)
                await core.by_day(number)  # the same orders with the same keys
            await core.at_night(day)
        await check(core, kills)
        await stopped_in_both(core, sessions[-1], kills)
    finally:
        core.end()
        await core.market.close()
    with capsys.disabled():
        print(f"\ntwo markets, kills in {dict(killed)} with --seed {seed}")


async def check(core: Both, rounds: int) -> None:
    engine = core.engine

    async def at_rest() -> bool:
        waiting = "SELECT count(*) FROM orders WHERE state <> 'FILLED'"
        unsent = "SELECT count(*) FROM outbox WHERE published_at IS NULL"
        return not await one(engine, waiting) and not await one(engine, unsent)

    await until(at_rest, 30)
    fills = await rows(
        engine,
        "SELECT o.idempotency_key, o.instrument_id, o.side, o.quantity, f.quantity, f.price, "
        "f.charges, f.currency FROM orders o JOIN fills f ON f.order_id = o.id",
    )
    asked = [f"{market}-{n}" for market in ("in", "us") for n in range(rounds)]
    assert sorted(f[0] for f in fills) == sorted(asked)

    # Each currency and each holding, worked out here from the fills alone.
    cash = {"INR": Decimal(1_000_000), "USD": Decimal(10_000)}
    held: Counter[str] = Counter()
    for key, name, side, wanted, quantity, price, charges, currency in fills:
        assert quantity == wanted, key
        assert currency == ("USD" if key.startswith("us") else "INR"), key
        sign = 1 if side == "BUY" else -1
        cash[currency] -= sign * quantity * price + charges
        held[name] += sign * quantity
    saved = "SELECT state FROM paper_accounts"
    account = (await rows(engine, saved))[0][0]
    ledger = await rows(
        engine,
        "SELECT e.currency, sum(l.amount) FROM ledger_lines l JOIN ledger_entries e "
        "ON e.id = l.entry_id WHERE l.ledger_account = 'cash' GROUP BY 1",
    )
    assert dict(map(tuple, ledger)) == cash
    assert Decimal(account["cash"]) == cash["INR"]
    stored = await rows(engine, "SELECT instrument_id, quantity FROM positions")
    assert dict(map(tuple, stored)) == dict(held)
    unbalanced = "SELECT entry_id FROM ledger_lines GROUP BY entry_id HAVING sum(amount) <> 0"
    assert await rows(engine, unbalanced) == []
    # The first dollars came once, however often it was killed.
    assert await one(engine, "SELECT count(*) FROM ledger_entries WHERE kind = 'GRANT'") == 1
    assert account["trading_state"]["state"] == "ACTIVE"
    async with create_sessions(engine)() as session:
        assert (await examine(session, "default-synthetic")).differences == ()
    numbers = "SELECT count(*), max((payload->>'sequence')::int) FROM outbox"
    assert tuple((await rows(engine, numbers))[0]) == (account["events_made"],) * 2


async def stopped_in_both(core: Both, day: date, rounds: int) -> None:
    """The stop button is saved, and core dies before it says so. Neither order comes back."""
    core.noon(day)
    await core.price()
    for symbol in (US, STOCK):
        await core.order(f"last-{symbol}", symbol, 0)
    stop = SetTradingState(state="HALTED", reason="Stopped in the test")
    await core.kill_in(core.client.send(stop), "after_commit", False, 0)
    await core.start(feed=False)
    await core.price()
    await core.at_night(day)
    states = await core.states()
    assert {states[f"last-{symbol}"] for symbol in (US, STOCK)} == {"CANCELED"}
    assert await one(core.engine, "SELECT count(*) FROM fills") == 2 * rounds
    state = "SELECT state->'trading_state'->>'state' FROM paper_accounts"
    assert await one(core.engine, state) == "HALTED"
