"""What to hold, and the orders that get there. Backtest and paper trading share this file.

A strategy is asked after a session closes. The paper account fills an order only at a later
close, so a price is never traded on in the same bar that produced the signal.
"""

from __future__ import annotations

import math
import time
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol

import numpy as np
import pandas as pd
from harness.market import MarketDataProvider
from harness.paper import AccountSnapshot, OrderTicket, OrderView, PaperAccount
from harness.research import BacktestSpec, rebalance_weights

STRATEGY_ID = "strategy"


class Strategy(Protocol):
    """A strategy that remembers something between sessions also has ``to_state()``, returning
    plain JSON values, and ``restore(state)``, so that a paper job can be restarted.
    """

    def decide(self, market: MarketDataProvider) -> Mapping[str, float] | None:
        """Target share of equity per stock, from prices up to ``market.last_session()``.

        ``None`` means leave the portfolio alone. A stock left out of the mapping is sold.
        """
        ...


class RankedStrategy:
    """The momentum, mean reversion and equal weight rules of :mod:`harness.research`."""

    def __init__(self, spec: BacktestSpec) -> None:
        self.spec = spec
        self._decided_on: date | None = None

    def to_state(self) -> dict[str, Any]:
        day = self._decided_on
        return {"decided_on": None if day is None else day.isoformat()}

    def restore(self, state: Mapping[str, Any]) -> None:
        day = state["decided_on"]
        self._decided_on = None if day is None else date.fromisoformat(day)

    def decide(self, market: MarketDataProvider) -> Mapping[str, float] | None:
        symbols = self.spec.symbols or [i.symbol for i in market.instruments()]
        close = market.panel(symbols)["close"]
        if self._decided_on is not None:
            since = int((close.index > pd.Timestamp(self._decided_on)).sum())
            if since < self.spec.rebalance_days:
                return None
        need = 0 if self.spec.strategy == "equal_weight" else self.spec.lookback
        if len(close) <= need:
            return None
        weights, _ = rebalance_weights(self.spec, close, np.array([len(close) - 1]))
        self._decided_on = market.last_session()
        return {str(s): float(w) for s, w in zip(close.columns, weights[0], strict=True) if w > 0}


def rebalance(
    snapshot: AccountSnapshot,
    targets: Mapping[str, float],
    prices: Mapping[str, float],
    *,
    cash_buffer: float = 0.02,
) -> list[OrderTicket]:
    """Market orders that move the account to ``targets``, sells first.

    Orders still waiting count as done, so the same shares are not ordered twice.

    Buys are sized a little low (``cash_buffer``) to leave room for slippage and charges, and never
    above the account's limit for one order. A sale over that limit is sent in parts, so that a
    stock can always be sold out. A holding that should be sold but has no price today still gets
    its ticket, so that :func:`submit` records why it was not sold.
    """
    held = {p.symbol: p for p in snapshot.positions}
    waiting: Counter[tuple[str, str]] = Counter()
    for order in snapshot.orders:
        if order.status == "OPEN":
            waiting[order.symbol, order.side] += order.quantity
    investable = float(snapshot.equity) * (1 - cash_buffer)
    cap = float(snapshot.limits.max_order_value) * (1 - cash_buffer)
    sells: list[OrderTicket] = []
    buys: list[OrderTicket] = []
    for symbol in sorted(set(held) | set(targets)):
        have = held[symbol].quantity if symbol in held else 0
        price = prices.get(symbol)
        if price is None or not math.isfinite(price) or price <= 0:
            if have and not targets.get(symbol) and held[symbol].sellable_quantity:
                quantity = held[symbol].sellable_quantity
                sells.append(OrderTicket(symbol=symbol, side="SELL", quantity=quantity))
            continue
        want = math.floor(investable * targets.get(symbol, 0.0) / price)
        have_after = have - waiting[symbol, "SELL"]
        if want < have_after:
            quantity = min(have_after - want, held[symbol].sellable_quantity)
            part = max(math.floor(cap / price), 1)
            while quantity > 0:
                sells.append(OrderTicket(symbol=symbol, side="SELL", quantity=min(part, quantity)))
                quantity -= part
        elif want > have_after + waiting[symbol, "BUY"]:
            quantity = min(want - have_after - waiting[symbol, "BUY"], math.floor(cap / price))
            if quantity > 0:
                buys.append(OrderTicket(symbol=symbol, side="BUY", quantity=quantity))
    return sells + buys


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
