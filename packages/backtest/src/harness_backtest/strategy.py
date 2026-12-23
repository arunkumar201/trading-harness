"""The built-in strategies, and sending orders to the account.

A strategy is asked after a session closes. The paper account fills an order only at a later
close, so a price is never traded on in the same bar that produced the signal.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
import pandas as pd
from harness.market import MarketDataProvider
from harness.paper import OrderTicket, OrderView, PaperAccount
from harness.research import BacktestSpec, rebalance_weights
from harness.strategy import BarView, PortfolioView, Signal

STRATEGY_ID = "strategy"


class RankedStrategy:
    """The momentum, mean reversion and equal weight rules of :mod:`harness.research`."""

    def __init__(self, spec: BacktestSpec) -> None:
        self.spec = spec
        self.id: str = spec.strategy
        self._decided_on: date | None = None

    @property
    def symbols(self) -> list[str] | None:
        """The only stocks it may choose, or None for every stock it is shown."""
        return self.spec.symbols

    @property
    def settings(self) -> dict[str, Any]:
        """What a run card needs to make this strategy again."""
        return self.spec.model_dump(mode="json")

    def to_state(self) -> dict[str, Any]:
        day = self._decided_on
        return {"decided_on": None if day is None else day.isoformat()}

    def restore(self, state: Mapping[str, Any]) -> None:
        day = state["decided_on"]
        self._decided_on = None if day is None else date.fromisoformat(day)

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal] | None:
        symbols = self.spec.symbols or [i.symbol for i in bars.instruments()]
        close = bars.panel(symbols)["close"]
        if self._decided_on is not None:
            since = int((close.index > pd.Timestamp(self._decided_on)).sum())
            if since < self.spec.rebalance_days:
                return None
        need = 0 if self.spec.strategy == "equal_weight" else self.spec.lookback
        if len(close) <= need:
            return None
        weights, _ = rebalance_weights(self.spec, close, np.array([len(close) - 1]))
        self._decided_on = bars.session
        return [Signal(str(s)) for s, w in zip(close.columns, weights[0], strict=True) if w > 0]


@dataclass(frozen=True, slots=True)
class Sent:
    """One ticket as the account took it. ``reason`` is set if it was refused."""

    day: date
    ticket: OrderTicket
    order: OrderView
    reason: str | None


class Pacer:
    """Keeps a batch of orders under the account's limit per second, by waiting."""

    def __init__(self, pause: Callable[[float], None] = time.sleep) -> None:
        self._pause = pause
        self._placed = 0

    def reset(self) -> None:
        self._placed = 0

    def wait(self, account: PaperAccount) -> None:
        """Call before an order is checked or placed."""
        if self._placed >= account.limits.max_orders_per_second:
            self._pause(1.05)
            self._placed = 0

    def placed(self) -> None:
        self._placed += 1


def submit(
    account: PaperAccount,
    market: MarketDataProvider,
    tickets: list[OrderTicket],
    *,
    strategy_id: str | None = STRATEGY_ID,
    pacer: Pacer | None = None,
) -> list[Sent]:
    """Send ``tickets`` in the market's newest session. Each waits for a later close.

    ``strategy_id`` marks them as automatic, so the account pauses the strategy after its limit of
    fills until a person resumes it.
    """
    day = market.last_session()
    pacer = pacer or Pacer()
    sent = []
    for ticket in tickets:
        pacer.wait(account)
        order = account.place_order(ticket, strategy_id=strategy_id)
        pacer.placed()
        sent.append(Sent(day, ticket, order, order.reason))
    return sent
