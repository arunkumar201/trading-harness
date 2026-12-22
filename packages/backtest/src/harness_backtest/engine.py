"""The loop: one session at a time, the same code for backtest and paper.

:class:`TradingRun` is what a paper trading job calls once per new session. :func:`run_backtest`
calls the same thing over past sessions. Each step moves the account to the new session, which fills
what was waiting, then asks the strategy what to hold and sends the orders. When something has to be
sold first, the buys go a session later, once the sales have brought in the cash.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import numpy as np
import pandas as pd
from harness.market import MarketDataProvider
from harness.paper import AccountSnapshot, OrderTicket, PaperAccount, RiskLimits
from harness.testing import SessionClock

from harness_backtest.account import DatedPaperAccount
from harness_backtest.bands import PriceBands
from harness_backtest.replay import ReplayProvider, sessions
from harness_backtest.strategy import Sent, Strategy, rebalance, submit

AccountFactory = Callable[[MarketDataProvider], PaperAccount]


class TradingRun:
    def __init__(
        self, account: PaperAccount, market: MarketDataProvider, strategy: Strategy
    ) -> None:
        self.account = account
        self.market = market
        self.strategy = strategy
        self.pending: dict[str, float] | None = None  # decided, waiting for sales to fill
        self._stepped: date | None = None

    def step(self) -> tuple[list[Sent], dict[str, float] | None]:
        """Handle the market's newest session. Returns (orders sent now, targets decided now)."""
        day = self.market.last_session()
        if day == self._stepped:
            return [], None
        self._stepped = day
        self.account.refresh()
        decided = self.strategy.decide(self.market)
        if decided is None:
            # The buys that waited for sales. A sale that was refused waits for the next decision.
            waiting = [] if self.pending is None else self._tickets(self.pending)
            tickets = [t for t in waiting if t.side == "BUY"]
            self.pending = None
        else:
            targets = dict(decided)
            tickets = self._tickets(targets)
            sells = [t for t in tickets if t.side == "SELL"]
            self.pending = targets if sells else None
            tickets = sells or tickets
        sent = submit(self.account, self.market, tickets)
        return sent, None if decided is None else dict(decided)

    def _tickets(self, targets: Mapping[str, float]) -> list[OrderTicket]:
        snapshot = self.account.snapshot()
        symbols = sorted({p.symbol for p in snapshot.positions} | set(targets))
        if not symbols:
            return []
        today = self.market.last_session()
        closes = self.market.raw_closes(symbols, start=today)
        prices = {} if closes.empty else {str(s): float(v) for s, v in closes.iloc[-1].items()}
        return rebalance(snapshot, targets, prices)


@dataclass(frozen=True, slots=True)
class Filled:
    """One fill, as the account's ledger recorded it."""

    day: date
    symbol: str
    side: str
    quantity: int
    price: float
    charges: float


@dataclass(frozen=True)
class RunResult:
    equity: pd.Series[float]
    benchmark: pd.Series[float]
    decisions: dict[date, dict[str, float]]
    sent: list[Sent]
    fills: list[Filled]
    account: AccountSnapshot
    synthetic: bool
    source: str
    adjusted: bool
    cancelled: list[str]  # why orders that had been accepted never filled
    bands: PriceBands
    stopped_on: date | None  # the day a risk limit engaged the kill switch
    untraded: list[str]  # held at the end, with no price on the last day


def run_backtest(
    source: MarketDataProvider,
    strategy: Strategy,
    *,
    start: date | None = None,
    end: date | None = None,
    starting_cash: float | Decimal = 1_000_000,
    limits: RiskLimits | None = None,
    bands: PriceBands | None = None,
    slippage_bps: float = 5.0,
    account_factory: AccountFactory | None = None,
) -> RunResult:
    """Replay ``strategy`` on ``source`` through the paper account.

    ``start`` is the first session the strategy is asked. Earlier prices stay visible to it.
    """
    days = sessions(source, start, end)
    if not days:
        raise ValueError("there are no sessions of prices in that range")
    market = ReplayProvider(source, days[0])
    account: PaperAccount
    if account_factory is None:
        # The clock follows the replay, so past prices count as fresh and every run is the same.
        account = DatedPaperAccount(
            market,
            starting_cash,
            limits,
            slippage_bps=slippage_bps,
            account_id="backtest",
            clock=SessionClock(market),
            bands=bands,
        )
    else:
        account = account_factory(market)
    run = TradingRun(account, market, strategy)

    equity: list[float] = []
    decisions: dict[date, dict[str, float]] = {}
    sent: list[Sent] = []
    fills: list[Filled] = []
    cancelled: list[str] = []
    stopped_on = None
    for day in days:
        market.advance_to(day)
        now, targets = run.step()
        sent += now
        if targets is not None:
            decisions[day] = targets
        snapshot = account.snapshot()
        equity.append(snapshot.equity)
        for event in account.drain_events():
            if event.type == "OrderCanceled":
                cancelled.append(event.payload["order"]["reason"])
            elif event.type == "OrderFilled":
                order = event.payload["order"]
                fills.append(
                    Filled(
                        day=day,
                        symbol=order["symbol"],
                        side=order["side"],
                        quantity=order["filled_quantity"],
                        price=float(order["average_price"]),
                        charges=float(order["charges"]),
                    )
                )
        if stopped_on is None and snapshot.trading_state == "HALTED":
            stopped_on = day

    index = pd.DatetimeIndex(days)
    meta = source.meta()
    final = account.snapshot()
    return RunResult(
        equity=pd.Series(equity, index=index, dtype=float),
        benchmark=_benchmark(source, days),
        decisions=decisions,
        sent=sent,
        fills=fills,
        account=final,
        synthetic=meta.synthetic,
        source=meta.source,
        adjusted=meta.adjusted,
        cancelled=cancelled,
        bands=account.bands if isinstance(account, DatedPaperAccount) else PriceBands(),
        stopped_on=stopped_on,
        untraded=_untraded(source, final, days[-1]),
    )


def _untraded(source: MarketDataProvider, account: AccountSnapshot, day: date) -> list[str]:
    held = [p.symbol for p in account.positions]
    if not held:
        return []
    close = source.raw_closes(held, start=day, end=day)
    return [s for s in held if close.empty or not np.isfinite(close[s].iloc[-1])]


def _benchmark(source: MarketDataProvider, days: list[date]) -> pd.Series[float]:
    """Daily returns of every stock held in equal parts, with no costs."""
    symbols = [i.symbol for i in source.instruments()]
    close = source.panel(symbols, start=days[0], end=days[-1])["close"].ffill()
    returns = close.pct_change(fill_method=None).replace([np.inf, -np.inf], np.nan)
    return returns.mean(axis=1).fillna(0.0)
