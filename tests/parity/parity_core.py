"""``core`` as the app runs it, filling at daily closes, on sessions that the test moves through.

``PARITY_PLAY`` names the sessions in ``days.py``. ``PARITY_BUG=slippage`` makes every market order
pay one tick more, to see that the test notices.
"""

from __future__ import annotations

import asyncio
import os
import sys
from datetime import date
from decimal import Decimal
from typing import Any

import harness.paper
from days import PLAYS
from fastapi import FastAPI
from harness.orders import OrderTicket
from harness.paper import AccountSnapshot, OrderPreview
from harness.testing import SessionClock
from harness_api.core.service import Core, serve
from harness_api.settings import Settings
from harness_backtest import ReplayProvider


def one_tick_more() -> None:
    """Plant the bug: market orders pay a tick more than they should."""
    right = harness.paper.market_price

    def wrong(last: Decimal, side: Any, slippage: Decimal, tick: Decimal) -> Decimal:
        price = right(last, side, slippage, tick)
        return price + tick if side == "BUY" else price - tick

    harness.paper.market_price = wrong  # type: ignore[attr-defined]


async def main() -> int:
    play = PLAYS[os.environ["PARITY_PLAY"]]
    market = ReplayProvider(play.source(), play.start)
    if os.environ.get("PARITY_BUG") == "slippage":
        one_tick_more()

    def extend(app: FastAPI, core: Core) -> None:
        @app.post("/test/session")
        async def session(day: date) -> AccountSnapshot:
            market.advance_to(day)
            return await core.paper.snapshot()

        @app.get("/test/account")
        async def account() -> AccountSnapshot:
            return await core.paper.snapshot()

        @app.post("/test/preview")
        async def preview(ticket: OrderTicket) -> OrderPreview:
            return await core.paper.apply(lambda a: a.preview(ticket), "account.refresh")

    return await serve(Settings(), market, clock=SessionClock(market), extend=extend)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
