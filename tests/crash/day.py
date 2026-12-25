"""One replayed day with a fixed strategy, on a ``core`` that may be killed on the way.

The trades are the recorded day of 21 December 2026. The orders depend only on those trades, never
on what became of an earlier order, so every run sends the same ones.

``Day`` gives the trades to the execution adapter. ``DayFills`` sends them as prices instead, and
the orders fill at them as in the app with ``PRACTICE_FILLS``.
"""

# ruff: noqa: S311 - the random numbers only have to be the same on every run
from __future__ import annotations

import asyncio
import contextlib
import os
import random
import signal
from collections import Counter
from collections.abc import Awaitable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
from core_support import ReplayedCore, rows
from day_fills import Market
from harness.calendar import IST
from harness.domain import InstrumentId
from harness.paper import OrderTicket
from harness.sample import SampleMarket, read_trades
from harness.sample.day import DAY
from harness.sample.trades import SEED, Trade
from harness_api.core.commands import CancelOrder, PlaceOrder
from harness_api.core.points import POINTS, Point
from harness_api.http import ApiError
from sqlalchemy.ext.asyncio import AsyncEngine

DAY_BEFORE = date(2026, 12, 18)
EVERY = 60  # an order after this many trades: 257 in the day
BATCH = 20
TICK = Decimal("0.05")

How = tuple[Point | None, bool]
"""Where to die, and whether only while filling."""
HOWS: list[How] = [*((point, False) for point in POINTS), (None, False)]
# Without an adapter nothing is submitted to one. A fill is saved by a save of its own.
DAY_FILL_HOWS: list[How] = [
    ("before_commit", True),
    ("after_commit", True),
    ("before_commit", False),
    ("after_commit", False),
    ("before_publish", False),
    ("after_publish", False),
    (None, False),
]


@dataclass(frozen=True)
class Kill:
    at: int
    """After this many trades of the day."""
    how: Point | None
    """The point in the code to die at, or None for a signal from outside at any moment."""
    delay: float
    """For the signal: seconds after a request was sent."""
    missed: int
    """Trades that pass while core is down."""
    filling: bool = False
    """Only when the point is reached while orders are being filled."""


def schedule(kills: int, seed: int, trades: int, hows: list[How] = HOWS) -> list[Kill]:
    """Spread over the day, one in each equal part of it, at a random place in that part."""
    rng = random.Random(seed)
    part = (trades * 0.95) / max(kills, 1)
    made = []
    for n in range(kills):
        at = int(part * (n + rng.random() * 0.5))
        how, filling = hows[n % len(hows)] if n < len(hows) else rng.choice(hows)
        made.append(Kill(at, how, rng.random() * 0.06, rng.randrange(25), filling))
    return made


@dataclass
class Order:
    key: str
    ticket: OrderTicket
    cancels: str | None = None
    """Key of an earlier order to cancel afterwards."""


def strategy(trades: list[Trade]) -> dict[int, Order]:
    """Which order to send after how many trades. All four types, both sides, some cancels."""
    last: dict[InstrumentId, Decimal] = {}
    orders: dict[int, Order] = {}
    keys: list[str] = []
    for n, trade in enumerate(trades, 1):
        last[trade.quote.instrument_id] = trade.quote.last
        if n % EVERY or len(last) < 8:
            continue
        i = len(orders)
        name = trade.quote.instrument_id  # the one that just traded, so its price is fresh
        price, buying = last[name], i % 2 == 0
        step = (price * Decimal("0.001") / TICK).to_integral_value() * TICK + TICK
        kind = ("MARKET", "LIMIT", "SL-M", "MARKET", "SL")[i % 5]
        near = (price / TICK).to_integral_value() * TICK
        prices: dict[str, Decimal] = {}
        if kind == "LIMIT":
            prices = {"price": near - step if buying else near + step}
        elif kind == "SL-M":
            prices = {"trigger_price": near + step if buying else near - step}
        elif kind == "SL":
            sign = 1 if buying else -1
            prices = {"trigger_price": near + sign * step, "price": near + sign * 2 * step}
        # Some are larger than one trade, so they fill in parts.
        large = buying and i % 6 == 0 and price < 300
        ticket = OrderTicket.model_validate(
            {
                "symbol": name.symbol,
                "side": "BUY" if buying else "SELL",
                "quantity": 150 if large else 1 + i % 3,
                "order_type": kind,
                **prices,
            }
        )
        keys.append(f"crash-{i}")
        orders[n] = Order(keys[-1], ticket, keys[i - 9] if i % 10 == 9 else None)
    return orders


@dataclass
class Result:
    kills: Counter[str] = field(default_factory=Counter)
    """How each process died."""
    sent: int = 0
    seen: dict[str, tuple[Any, ...]] = field(default_factory=dict)
    """Every fill that was in the database right after a kill."""
    forced: int = 0
    """Kills whose point the day never reached, so that core was killed from outside."""


class Day(ReplayedCore):
    def __init__(self, engine: AsyncEngine, folder: Path, redis_url: str) -> None:
        super().__init__(engine.url.render_as_string(hide_password=False), folder, redis_url)
        self.engine = engine
        self.trades: list[Trade] = []
        self.done = 0
        self.latest: dict[InstrumentId, Trade] = {}
        self.ids: dict[str, str] = {}
        self.result = Result()

    async def run(self, kills: list[Kill]) -> Result:
        self.now = datetime.combine(DAY_BEFORE, time(9, 15), IST)
        await self.start()
        await self.buy_the_day_before()
        self.trades, self.done = read_trades(), 0
        orders, left = strategy(self.trades), list(kills)
        while self.done < len(self.trades) or left:
            if left and left[0].at <= self.done:
                await self.kill(left.pop(0), orders)
            await self.due(orders)
            stops = [n for n in orders if n > self.done] + [k.at for k in left[:1]]
            await self.go_on(min([len(self.trades), self.done + BATCH, *stops]))
        await self.due(orders)
        await self.close()
        return self.result

    async def close(self) -> None:
        """The close: orders that still wait expire."""
        self.now += timedelta(hours=1)
        await self.http.post("/test/clock", params={"now": self.now.isoformat()})

    async def buy_the_day_before(self) -> None:
        """Shares to sell, since those bought in a day can't be sold in it."""
        names = sorted({t.quote.instrument_id for t in read_trades()})
        self.trades = SampleMarket(SEED, DAY).trades(names, DAY_BEFORE)[:400]
        self.done = 0
        await self.go_on(200)
        for n, name in enumerate(names):
            quantity = min(100, int(40_000 / self.latest[name].quote.last))
            ticket = OrderTicket(symbol=name.symbol, side="BUY", quantity=quantity)
            await self.client.send(PlaceOrder(ticket=ticket), f"before-{n}")
            await self.go_on(self.done + 10)  # so that time passes: orders have a limit per second
        await self.go_on(400)
        held = await rows(self.engine, "SELECT count(*) FROM positions")
        assert held[0][0] == len(names), await rows(
            self.engine, "SELECT instrument_id, quantity, filled_quantity, state FROM orders"
        )

    async def go_on(self, to: int) -> None:
        """Send the trades up to number ``to``."""
        batch = self.trades[self.done : to]
        for start in range(0, len(batch), BATCH):
            await self.send(*(self._pass(t) for t in batch[start : start + BATCH]))

    def _pass(self, trade: Trade) -> dict[str, Any]:
        self.done += 1
        self.now = max(self.now, trade.quote.received_ts)
        self.latest[trade.quote.instrument_id] = trade
        return {"quote": trade.quote.model_dump(mode="json"), "quantity": trade.quantity}

    async def feed(self) -> None:
        """While core recovers the day goes on: the table of newest prices, then new trades."""
        newest = [
            {"quote": t.quote.model_dump(mode="json"), "quantity": t.quantity}
            for t in self.latest.values()
        ]
        await self.send(*newest)
        await self.go_on(self.done + 10)

    async def due(self, orders: dict[int, Order]) -> None:
        """Send the orders whose time has come. The same key again after a crash."""
        for n in sorted(n for n in orders if n <= self.done):
            await self.submit(orders[n])
            del orders[n]  # only now: after a crash it is sent again

    async def submit(self, order: Order) -> None:
        view = await self.client.send(PlaceOrder(ticket=order.ticket), order.key)
        if self.ids.setdefault(order.key, view["id"]) != view["id"]:
            raise AssertionError(f"{order.key} gave a second order")
        self.result.sent = len(self.ids)
        if order.cancels is not None:
            with contextlib.suppress(ApiError):  # most have filled by now
                await self._answered(
                    self.client.send(CancelOrder(order_id=self.ids[order.cancels]))
                )

    async def _answered(self, asked: Awaitable[Any]) -> None:
        try:
            await asked
        except ApiError as error:
            if error.code in ("outcome_unknown", "unavailable"):
                raise ConnectionError(error.code) from error
            raise

    async def kill(self, kill: Kill, orders: dict[int, Order]) -> None:
        """One process ends with SIGKILL, and the next one takes over."""
        assert self.process is not None
        if kill.how is None:
            await self._signal(kill)
        else:
            await self.crash_at(kill.how, kill.filling)
            await self._until_dead(orders)
        if self.process.poll() is None:
            await self._gone()
        assert await asyncio.to_thread(self.process.wait, 20) == -signal.SIGKILL
        how = kill.how or "signal"
        self.result.kills[f"filling: {how}" if kill.filling else how] += 1
        await self.http.aclose()
        await self.client.close()
        await self.remember()
        for trade in self.trades[self.done : self.done + kill.missed]:
            self._pass(trade)
        await self.start()

    async def _signal(self, kill: Kill) -> None:
        busy = asyncio.create_task(self.go_on(self.done + BATCH))
        await asyncio.sleep(kill.delay)
        assert self.process is not None
        os.kill(self.process.pid, signal.SIGKILL)
        await asyncio.gather(busy, return_exceptions=True)

    async def _until_dead(self, orders: dict[int, Order]) -> None:
        """Go on with the day until core reaches the point it dies at."""
        while self.done < len(self.trades):
            try:
                await self.due(orders)
                await self.go_on(min(self.done + BATCH, len(self.trades)))
            except (httpx.TransportError, ConnectionError):
                return
            except ApiError as error:
                if error.code in ("outcome_unknown", "unavailable"):
                    return
                raise
            assert self.process is not None
            if self.process.poll() is not None:
                return

    async def _gone(self) -> None:
        """A request can fail a moment before the process has ended. If it lives on, end it."""
        assert self.process is not None
        with contextlib.suppress(Exception):
            await asyncio.to_thread(self.process.wait, 5)
        if self.process.poll() is None:
            os.kill(self.process.pid, signal.SIGKILL)
            self.result.forced += 1

    async def remember(self) -> None:
        found = await rows(self.engine, "SELECT id, order_id, quantity, price, charges FROM fills")
        now = {row[0]: tuple(row) for row in found}
        for fill_id, fill in self.result.seen.items():
            assert now.get(fill_id) == fill, f"fill {fill_id} was lost or changed"
        self.result.seen = now


class DayFills(Day):
    """The same day and orders, where core hears the trades as prices from the market process."""

    def __init__(
        self, engine: AsyncEngine, folder: Path, redis_url: str, gap: range = range(0)
    ) -> None:
        """``gap``: the numbers of the day's trades that bring no price."""
        super().__init__(engine, folder, redis_url)
        self.market = Market(redis_url)
        self.gap = gap
        self.quiet: list[datetime] = []
        """When the table went out without a new price in it."""

    def environment(self) -> dict[str, str]:
        return {"REPLAY_FILLS": "day"}

    async def start(self, *, price_wait: float = 30, feed: bool = True) -> None:
        await super().start(price_wait=price_wait, feed=False)  # a start waits for no price

    def _pass(self, trade: Trade) -> dict[str, Any]:
        sent = super()._pass(trade)
        quote = trade.quote
        if not (quote.received_ts.astimezone(IST).date() == DAY and self.done - 1 in self.gap):
            self.market.price(quote.instrument_id.symbol, quote.last, quote.received_ts)
        return sent

    async def go_on(self, to: int) -> None:
        batch = self.trades[self.done : to]
        for start in range(0, len(batch), BATCH):
            before = dict(self.market.table)
            for trade in batch[start : start + BATCH]:
                self._pass(trade)
            if self.market.table == before:
                self.quiet.append(self.now)
            await self.market.publish(self.http, self.now)

    async def run(self, kills: list[Kill]) -> Result:
        try:
            return await super().run(kills)
        finally:
            await self.market.close()

    async def close(self) -> None:
        """Every stock trades once more, so that no market order is left without a later price."""
        self.now += timedelta(seconds=2)
        for symbol, quote in list(self.market.table.items()):
            self.market.price(symbol, quote.price, self.now)
        await self.market.publish(self.http, self.now)


__all__ = ["DAY_FILL_HOWS", "Day", "DayFills", "Kill", "Result", "schedule", "strategy"]
