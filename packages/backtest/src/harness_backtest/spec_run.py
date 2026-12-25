"""Runs a :class:`harness.research.BacktestSpec` on the paper account, as the app's jobs do.

The result has the same shape as the quick backtest's, so one screen shows both.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, fields
from datetime import date
from decimal import Decimal
from typing import Any, cast

import numpy as np
import pandas as pd
from harness.charges import Charges, Side, broker_charges
from harness.ledger import POSITION
from harness.market import MarketDataProvider
from harness.money import ZERO, money
from harness.research import (
    MIN_SESSIONS,
    BacktestMetrics,
    BacktestReport,
    BacktestSpec,
    BacktestTrade,
    CostTotals,
    EquityPoint,
    fold_reports,
)
from harness.strategy.registry import StrategyEntry, StrategyRegistry
from harness.tools import ToolError

from harness_backtest.engine import OnSession, RunResult, run_backtest
from harness_backtest.metrics import before_costs
from harness_backtest.replay import charged, sessions
from harness_backtest.report import build_report
from harness_backtest.run_card import run_card
from harness_backtest.strategy import RankedStrategy
from harness_backtest.version_check import check_version
from harness_backtest.versions import code_version, data_version, digest

STRATEGIES = StrategyRegistry(
    StrategyEntry(name, 1, RankedStrategy)
    for name in ("momentum", "mean_reversion", "equal_weight")
)

MOST_TRADES = 1000
"""In a saved report. A daily rebalance of every stock would make hundreds of thousands."""


@dataclass(frozen=True, slots=True)
class Plan:
    """A spec that can run, with the days it will trade on."""

    spec: BacktestSpec
    strategy: StrategyEntry
    ranked_from: date
    """The first day with enough prices to rank the stocks. ``start`` is later if that day has no
    charge rates."""
    start: date
    end: date
    sessions: int
    fingerprint: str
    """The same for the same spec, strategy version, prices and code."""


def plan_run(
    source: MarketDataProvider,
    spec: BacktestSpec,
    version: int | None = None,
    strategies: StrategyRegistry = STRATEGIES,
) -> Plan:
    """Check ``spec`` without running it. Raises a ``ToolError`` that says what is wrong."""
    strategy = strategies.get(spec.strategy, version)
    symbols = sorted({s.strip().upper() for s in spec.symbols}) if spec.symbols else None
    spec = spec.model_copy(update={"symbols": symbols})
    source.panel(symbols or [i.symbol for i in source.instruments()], end=spec.end)  # they exist
    days = sessions(source, None, spec.end)
    lookback = 0 if spec.strategy == "equal_weight" else spec.lookback
    # The days that only feed the first ranking are not part of the test.
    ranked = max(lookback, 0 if spec.start is None else sum(day < spec.start for day in days))
    unpaid = 0 if spec.costs == "zero" else len(days) - len(charged(days))
    first = max(ranked, unpaid)
    if len(days) - first < MIN_SESSIONS:
        raise ToolError(
            f"There are only {len(days)} sessions of prices here. This test needs at least "
            f"{first + MIN_SESSIONS}. Use a shorter lookback, an earlier start or more history."
        )
    settings = [spec.model_dump(mode="json"), strategy.name, strategy.version]
    return Plan(
        spec=spec,
        strategy=strategy,
        ranked_from=days[ranked],
        start=days[first],
        end=days[-1],
        sessions=len(days) - first,
        fingerprint=digest([settings, data_version(source, days[-1]), code_version()]),
    )


def run_spec(
    source: MarketDataProvider,
    spec: BacktestSpec,
    version: int | None = None,
    strategies: StrategyRegistry = STRATEGIES,
    on_session: OnSession | None = None,
) -> BacktestReport:
    plan = plan_run(source, spec, version, strategies)
    result = run_backtest(
        source,
        plan.strategy.make(plan.spec),
        start=plan.ranked_from,  # so that the report can say why it starts later
        end=plan.end,
        starting_cash=Decimal(str(spec.initial_capital)),
        slippage_bps=spec.slippage_bps,
        costs=spec.costs,
        on_session=on_session,
    )
    return _report(source, plan, result)


def _report(source: MarketDataProvider, plan: Plan, result: RunResult) -> BacktestReport:
    spec = plan.spec
    # After the run: the check briefly swaps the prices of ``source``.
    figures = build_report(result, lookahead=check_version(source, plan.strategy))
    warnings: list[str] = figures.pop("warnings")
    del figures["equity"]  # in the report itself, beside the other two curves
    if spec.start is not None and not result.starts_late and (plan.start - spec.start).days > 7:
        warnings.append(
            f"Trading starts on {plan.start}, because earlier prices are needed to rank."
        )
    held = len(spec.symbols or source.instruments())
    if spec.strategy != "equal_weight":
        held = min(held, spec.top_n)
    most = result.account.limits.max_order_value
    if spec.initial_capital / held > most:
        warnings.append(
            f"The paper account takes orders up to ₹{most:,.0f}. With ₹{spec.initial_capital:,.0f} "
            f"in {held} stocks each one needs more, so much of the money stayed in cash."
        )
    if spec.slippage_bps == 0:
        warnings.append("Slippage is turned off, so the net result is too good.")
    metrics, gross = figures["metrics"], figures["before_costs"]["annual_return"]
    net = metrics["annual_return"]
    index = cast("pd.DatetimeIndex", result.equity.index)
    benchmark = result.starting_cash * (1 + result.benchmark).cumprod()
    traded = figures["sessions"]  # after a stop there is nothing left to test
    trades, closed_profit = trade_list(result)
    return BacktestReport(
        spec=spec,
        metrics=BacktestMetrics(
            net_cagr=net,
            gross_cagr=gross,
            net_sharpe=metrics["sharpe"],
            net_max_drawdown=metrics["max_drawdown"],
            annual_turnover=metrics["annual_turnover"],
            cost_drag=None if net is None or gross is None else round(gross - net, 6),
            total_cost_inr=metrics["costs_inr"],
            final_net_value=metrics["final_value"],
        ),
        costs=_cost_totals(result, spec.costs),
        equity=[
            EquityPoint(date=day, gross=round(g, 2), net=round(n, 2), benchmark=round(b, 2))
            for day, g, n, b in zip(
                index.date, before_costs(result), result.equity, benchmark, strict=True
            )
        ],
        folds=fold_reports(
            index[:traded],
            result.equity.to_numpy(dtype=float)[:traded],
            cast("np.ndarray", benchmark.to_numpy(dtype=float))[:traded],
        ),
        warnings=warnings,
        meta=source.meta(),
        engine="paper",
        strategy_version=plan.strategy.version,
        figures=figures,
        run_card=_card(result),
        trades=trades[-MOST_TRADES:],
        trades_left_out=max(0, len(trades) - MOST_TRADES),
        closed_profit=closed_profit,
    )


@dataclass(slots=True)
class _Holding:
    since: date
    shares: int = 0
    cost: Decimal = ZERO
    charges: Decimal = ZERO  # of the buys, for the shares still held


def trade_list(result: RunResult) -> tuple[list[BacktestTrade], Decimal]:
    """Every trade, in the order it ended with those still held last, and the profit on what sold.

    Read from the ledger, so the money is what the account booked: a sale gives up its share of the
    cost as the account does. Each sale is one trade. The profit also has the cash for part shares
    at a split, which is in no trade. It covers the whole run, also after a stop.
    """
    held: dict[str, _Holding] = {}
    trades: list[BacktestTrade] = []
    profit = ZERO
    for entry in result.ledger:
        fill = entry.fill
        symbol = entry.symbol if fill is None else fill.symbol
        if symbol is None:
            continue
        cost = entry.postings.get(POSITION + symbol, ZERO)  # what the holding's cost changed by
        holding = held.setdefault(symbol, _Holding(since=entry.session))
        if fill is None:  # a split or bonus, which can pay cash for a part of a share
            holding.shares += entry.shares
            profit -= entry.postings.get("realised", ZERO)  # a profit is a credit
            if not holding.shares:  # no sale will come to take the buy charges off
                profit -= holding.charges
        elif fill.side == "BUY":
            holding.shares += fill.quantity
            holding.charges += fill.charges
        else:
            bought = money(holding.charges * fill.quantity / holding.shares)
            charges = bought + fill.charges
            made = fill.price * fill.quantity + cost - charges  # a sale's ``cost`` is negative
            trades.append(
                BacktestTrade(
                    symbol=symbol,
                    quantity=fill.quantity,
                    entry_day=holding.since,
                    entry_price=money(holding.cost / holding.shares),
                    exit_day=entry.session,
                    exit_price=fill.price,
                    charges=charges,
                    net_profit=made,
                )
            )
            profit += made
            holding.shares -= fill.quantity
            holding.charges -= bought
        holding.cost += cost
        if not holding.shares:
            del held[symbol]
    trades += [
        BacktestTrade(
            symbol=symbol,
            quantity=holding.shares,
            entry_day=holding.since,
            entry_price=money(holding.cost / holding.shares),
            exit_day=None,
            exit_price=None,
            charges=holding.charges,
            net_profit=None,
        )
        for symbol, holding in sorted(held.items())
    ]
    return trades, profit


def _cost_totals(result: RunResult, costs: str) -> CostTotals:
    """What each kind of charge came to. They add up to what the ledger booked."""
    total = Charges()
    sold: defaultdict[date, set[str]] = defaultdict(set)
    for fill in result.fills:
        # The depository charge is taken once per stock per day.
        dp = fill.side == "SELL" and fill.symbol not in sold[fill.day]
        if fill.side == "SELL":
            sold[fill.day].add(fill.symbol)
        value = Decimal(str(fill.price)) * fill.quantity
        total += broker_charges(fill.day, cast("Side", fill.side), value, costs, dp=dp)
    parts = {f.name: float(getattr(total, f.name)) for f in fields(total)}
    return CostTotals(**parts, slippage=round(sum(f.slippage for f in result.fills), 2))


def _card(result: RunResult) -> dict[str, Any]:
    card: dict[str, Any] = json.loads(run_card(result).to_json())
    return card
