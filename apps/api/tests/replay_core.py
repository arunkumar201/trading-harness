"""``core`` as its own process on a replayed day, for tests that kill it.

It is the real process: the same lease, command loop, database and relay. Only the clock, the
prices and the trades come from the test, and it can be told to die at a named point.

``REPLAY_NOW`` is the time it starts at, and ``REPLAY_CLOSES`` the last day with daily prices.
``REPLAY_PRICE_WAIT`` is how many seconds a start waits for prices.
"""

from __future__ import annotations

import asyncio
import os
import signal
import sys
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from harness.domain import Quantity, Quote
from harness.execution import PaperExecution
from harness.market import SyntheticProvider
from harness_api.core import points
from harness_api.core.execution import Execution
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


def die() -> None:
    os.kill(os.getpid(), signal.SIGKILL)


async def main() -> int:
    clock = ReplayClock(datetime.fromisoformat(os.environ["REPLAY_NOW"]))
    provider = SyntheticProvider(end=date.fromisoformat(os.environ["REPLAY_CLOSES"]))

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

        @app.post("/test/crash/{point}")
        async def crash(point: points.Point) -> dict[str, Any]:
            points.hooks[point] = die
            return {}

    return await serve(
        Settings(),
        provider,
        clock=clock,
        execution=execution,
        extend=extend,
        price_wait=timedelta(seconds=float(os.environ.get("REPLAY_PRICE_WAIT", "30"))),
    )


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
