"""``core`` as its own process on a replayed day, for tests that kill it.

It is the real process: the same lease, command loop, database and relay. Only the clock, the
prices and the trades come from the test, and it can be told to die at a named point.

``REPLAY_NOW`` is the time it starts at, and ``REPLAY_CLOSES`` the last day with daily prices.
``REPLAY_PRICE_WAIT`` is how many seconds a start waits for prices, and
``REPLAY_BUG`` breaks something on purpose.

``REPLAY_FILLS=day`` fills orders as the app does with ``PRACTICE_FILLS``: there is no execution
adapter, and the prices are those that the test sends as the market process (``day_fills``).
"""

from __future__ import annotations

import asyncio
import os
import signal
import sys
from contextvars import ContextVar
from datetime import date, datetime, timedelta
from typing import Any

from day_fills import watch_looks
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from harness.domain import Quantity, Quote
from harness.execution import PaperExecution
from harness.market import SyntheticProvider
from harness.orders import Order
from harness_api.bus import RedisBus
from harness_api.core import points, service
from harness_api.core.envelopes import to_envelope
from harness_api.core.execution import Execution
from harness_api.core.repository import Repository
from harness_api.core.service import Core, serve
from harness_api.paper import PaperService
from harness_api.settings import Settings
from pydantic import BaseModel


class Trade(BaseModel):
    quote: Quote
    quantity: Quantity


class ReplayClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


_FILLING: ContextVar[bool] = ContextVar("filling", default=False)


def die() -> None:
    os.kill(os.getpid(), signal.SIGKILL)


def die_while_filling() -> None:
    if _FILLING.get():
        die()


def mark_fills() -> None:
    """So that ``die_while_filling`` knows the save of a fill from that of an order."""
    match = PaperService.match

    async def marked(self: PaperService) -> None:
        token = _FILLING.set(True)
        try:
            await match(self)
        finally:
            _FILLING.reset(token)

    PaperService.match = marked  # type: ignore[method-assign]


def plant(bug: str) -> None:
    """Break core on purpose, to see that the crash test notices."""
    if bug == "known_price":  # as if every order had been placed a day earlier
        Order.asked_at = property(lambda order: order.placed_at - timedelta(days=1))  # type: ignore[assignment,method-assign]
        return
    save = Repository.save

    async def broken(self: Repository, session: Any, *change: Any) -> None:
        await save(self, session, *change)
        if bug == "events_saved_later":  # no longer one transaction with the account
            await session.commit()
        elif bug == "publish_before_commit":
            *_, events, trace_id = change
            bus = RedisBus.from_url(os.environ["REDIS_URL"])
            for event in events:
                saved = {**event.model_dump(mode="json"), "trace_id": trace_id}
                await bus.publish("orders", to_envelope(saved))
            await bus.close()
        else:
            raise ValueError(f"no such bug: {bug}")

    Repository.save = broken  # type: ignore[method-assign]


async def main() -> int:
    clock = ReplayClock(datetime.fromisoformat(os.environ["REPLAY_NOW"]))
    provider = SyntheticProvider(end=date.fromisoformat(os.environ["REPLAY_CLOSES"]))
    by_day = os.environ.get("REPLAY_FILLS") == "day"

    def execution(paper: PaperService) -> Execution:
        return Execution(paper, PaperExecution(clock, slippage_bps=5), clock)

    def extend(app: FastAPI, core: Core) -> None:
        @app.post("/test/trades")
        async def trades(batch: list[Trade]) -> JSONResponse:
            for trade in batch:
                clock.now = max(clock.now, trade.quote.received_ts)
                try:
                    await core.trade(trade.quote, trade.quantity)
                except Exception as error:
                    return JSONResponse({"error": repr(error)}, 503)
            return JSONResponse({"ready": core.ready()})

        if by_day:
            watch_looks(app, core, lambda now: setattr(clock, "now", now))

        @app.post("/test/clock")
        async def set_clock(now: datetime) -> dict[str, Any]:
            clock.now = now
            return {}

        @app.post("/test/crash/{point}")
        async def crash(point: points.Point, filling: bool = False) -> dict[str, Any]:
            points.hooks[point] = die_while_filling if filling else die
            return {}

    if by_day:
        mark_fills()
        service.LOOK_SECONDS = 0.02
    if bug := os.environ.get("REPLAY_BUG"):
        plant(bug)
    return await serve(
        Settings(),
        provider,
        clock=clock,
        execution=None if by_day else execution,
        extend=extend,
        price_wait=timedelta(seconds=float(os.environ.get("REPLAY_PRICE_WAIT", "30"))),
    )


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
