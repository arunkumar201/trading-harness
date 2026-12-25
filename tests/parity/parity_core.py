"""``core`` as the app runs it, filling at daily closes, on sessions that the test moves through.

``PARITY_PLAY`` names the sessions in ``days.py``. ``PARITY_FILLS=day`` lets orders fill during the
day as with ``PRACTICE_FILLS``, at prices that the test sends as the market process (``day_fills``).
``PARITY_BUG=slippage`` makes every market order pay one tick more, to see that the test notices.
"""

from __future__ import annotations

import asyncio
import os
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import harness.paper
from day_fills import watch_looks
from days import PLAYS, close_of
from fastapi import FastAPI
from harness.market import ShareAction
from harness.orders import OrderTicket
from harness.paper import AccountSnapshot, OrderPreview
from harness.testing import SessionClock
from harness_api.core import service
from harness_api.core.india import indian_rules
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


class Announced(ReplayProvider):
    """A replay that already knows the splits of the day being traded, as the app does."""

    def share_actions(self, symbols: list[str], start: date, end: date) -> list[ShareAction]:
        return self._source.share_actions(symbols, start, end)


class DayClock:
    """Stands where the test puts it, and moves a second for each call, so orders stay apart."""

    def __init__(self, now: datetime) -> None:
        self.set(now)

    def set(self, now: datetime) -> None:
        self._now, self._calls = now, 0

    def __call__(self) -> datetime:
        self._calls += 1
        return self._now + timedelta(seconds=self._calls)


async def main() -> int:
    play = PLAYS[os.environ["PARITY_PLAY"]]
    by_day = os.environ.get("PARITY_FILLS") == "day"
    source, settings = play.source(), Settings()
    # Before the prices are marked as sample: the rules don't read an instrument file for those.
    rules = indian_rules(source, settings.instruments_file)
    if by_day:
        source.synthetic = True  # no others may fill an order during the day
        service.LOOK_SECONDS = 0.02
    market = (Announced if by_day else ReplayProvider)(source, play.start)
    clock = DayClock(close_of(play.start)) if by_day else SessionClock(market)
    if os.environ.get("PARITY_BUG") == "slippage":
        one_tick_more()

    def extend(app: FastAPI, core: Core) -> None:
        if isinstance(clock, DayClock):
            core.paper.rules = rules
            watch_looks(app, core, clock.set)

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

    return await serve(settings, market, clock=clock, extend=extend)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
