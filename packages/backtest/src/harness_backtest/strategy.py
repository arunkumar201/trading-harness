"""What to hold, and the orders that get there. Backtest and paper trading share this file.

A strategy is asked after a session closes. Its orders are sent in the next session, so a price is
never traded on in the same bar that produced the signal.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol

import numpy as np
from harness.market import MarketDataProvider
from harness.paper import AccountSnapshot, OrderTicket, OrderView, PaperAccount
from harness.research import BacktestSpec, rebalance_weights

from harness_backtest.bands import PriceBands


class Strategy(Protocol):
    def decide(self, market: MarketDataProvider) -> Mapping[str, float] | None:
        """Target share of equity per stock, from prices up to ``market.last_session()``.

        ``None`` means leave the portfolio alone. A stock left out of the mapping is sold.
        """
        ...


class RankedStrategy:
    """The momentum, mean reversion and equal weight rules of :mod:`harness.research`."""

    def __init__(self, spec: BacktestSpec) -> None:
        self.spec = spec
        self._waited: int | None = None

    def decide(self, market: MarketDataProvider) -> Mapping[str, float] | None:
        if self._waited is not None and self._waited + 1 < self.spec.rebalance_days:
            self._waited += 1
            return None
        symbols = self.spec.symbols or [i.symbol for i in market.instruments()]
        close = market.panel(symbols)["close"]
        need = 0 if self.spec.strategy == "equal_weight" else self.spec.lookback
        if len(close) <= need:
            return None
        weights, _ = rebalance_weights(self.spec, close, np.array([len(close) - 1]))
        self._waited = 0
        return {str(s): float(w) for s, w in zip(close.columns, weights[0], strict=True) if w > 0}


def rebalance(
    snapshot: AccountSnapshot,
    targets: Mapping[str, float],
    prices: Mapping[str, float],
    *,
    cash_buffer: float = 0.02,
) -> list[OrderTicket]:
    """Market orders that move the account to ``targets``. Sells come first, to free the cash.

    Buys are sized a little low (``cash_buffer``) to leave room for slippage and charges, and never
    above the account's limit for one order. A sale over that limit is sent in parts, so that a
    stock can always be sold out. A holding that should be sold but has no price today still gets
    its ticket, so that :func:`submit` records why it was not sold.
    """
    held = {p.symbol: p for p in snapshot.positions}
    investable = snapshot.equity * (1 - cash_buffer)
    cap = snapshot.limits.max_order_value * (1 - cash_buffer)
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
        if want < have:
            quantity = min(have - want, held[symbol].sellable_quantity)
            part = max(math.floor(cap / price), 1)
            while quantity > 0:
                sells.append(OrderTicket(symbol=symbol, side="SELL", quantity=min(part, quantity)))
                quantity -= part
        elif want > have:
            quantity = min(want - have, math.floor(cap / price))
            if quantity > 0:
                buys.append(OrderTicket(symbol=symbol, side="BUY", quantity=quantity))
    return sells + buys


@dataclass(frozen=True, slots=True)
class Sent:
    """What happened to one ticket. ``order`` is None if it never reached the account."""

    day: date
    ticket: OrderTicket
    order: OrderView | None
    reason: str | None


def submit(
    account: PaperAccount,
    market: MarketDataProvider,
    tickets: list[OrderTicket],
    bands: PriceBands,
) -> list[Sent]:
    """Send ``tickets`` in the market's newest session, holding back any at a circuit limit."""
    day = market.last_session()
    out = []
    for ticket in tickets:
        close = market.panel([ticket.symbol])["close"].iloc[:, 0]
        if close.empty or not math.isfinite(close.iloc[-1]):
            out.append(Sent(day, ticket, None, "The stock did not trade."))
            continue
        # The band is set from the last close the stock had, even after days without a trade.
        earlier = close.iloc[:-1].dropna()
        if not earlier.empty:
            price, previous = (
                Decimal(str(round(float(v), 2))) for v in (close.iloc[-1], earlier.iloc[-1])
            )
            if bands.locked(ticket.symbol, day, ticket.side, price, previous):
                out.append(Sent(day, ticket, None, "Locked at the circuit limit."))
                continue
        order = account.place_order(ticket)
        out.append(Sent(day, ticket, order, order.reason))
    return out
