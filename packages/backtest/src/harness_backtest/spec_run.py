"""Runs a :class:`harness.research.BacktestSpec` on the paper account, as the app's jobs do.

The result has the same shape as the quick backtest's, so one screen shows both.
"""

from __future__ import annotations

import json
import time
from collections import defaultdict
from contextlib import suppress
from dataclasses import dataclass, fields
from datetime import date
from decimal import Decimal
from functools import partial
from typing import Any, cast

import numpy as np
import pandas as pd
from backtest.models import TradeRecord
from harness.market import MarketDataProvider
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

from harness_backtest.canary import Lookahead, check_lookahead
from harness_backtest.charges import Charges, Side, broker_charges
from harness_backtest.engine import OnSession, RunResult, run_backtest
from harness_backtest.metrics import before_costs
from harness_backtest.replay import sessions
from harness_backtest.report import Held, build_report, trades_and_held
from harness_backtest.run_card import run_card
from harness_backtest.strategy import RankedStrategy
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
    first = max(lookback, 0 if spec.start is None else sum(day < spec.start for day in days))
    if len(days) - first < MIN_SESSIONS:
        raise ToolError(
            f"There are only {len(days)} sessions of prices here. This test needs at least "
            f"{first + MIN_SESSIONS}. Use a shorter lookback, an earlier start or more history."
        )
    settings = [spec.model_dump(mode="json"), strategy.name, strategy.version]
    return Plan(
        spec=spec,
        strategy=strategy,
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
    check_until: float | None = None,
) -> BacktestReport:
    """Run ``spec``, then check that its strategy uses no later prices.

    The check takes about three times as long as the run. ``on_session`` hears that all sessions are
    done again and again while it lasts. It gives up when ``time.monotonic()`` passes
    ``check_until``, or when memory runs out, and the report then warns that nobody checked.
    """
    plan = plan_run(source, spec, version, strategies)
    replay = partial(
        run_backtest,
        starting_cash=Decimal(str(spec.initial_capital)),
        slippage_bps=spec.slippage_bps,
        costs=spec.costs,
    )
    result = replay(
        source,
        plan.strategy.make(plan.spec),
        start=plan.start,
        end=plan.end,
        on_session=on_session,
    )

    def still_checking(_done: int, _total: int) -> None:
        if check_until is not None and time.monotonic() > check_until:
            raise _OutOfTime
        if on_session is not None:
            on_session(plan.sessions, plan.sessions)

    lookahead = None
    # Fewer days and one kind of noise, where the check of our own strategies in the tests has
    # more: the person is waiting.
    with suppress(_OutOfTime, MemoryError):
        still_checking(0, 0)  # before anything is built for it
        if result.decisions:  # else there is nothing to check
            lookahead = check_lookahead(
                source,
                lambda _: plan.strategy.make(plan.spec),
                start=plan.start,
                end=plan.end,
                checks=3,
                seeds=(1,),
                real=result,
                replay=partial(replay, on_session=still_checking),
                also=plan.spec.symbols or (),
            )
        if lookahead and plan_run(source, spec, version, strategies).fingerprint != (
            plan.fingerprint
        ):
            # New prices came in since the run, as every evening. They can change a decision too,
            # so this says nothing about the strategy.
            lookahead = None
    return _report(source, plan, result, lookahead)


class _OutOfTime(Exception):
    """The look-ahead check has used up its time."""


def _report(
    source: MarketDataProvider, plan: Plan, result: RunResult, lookahead: list[Lookahead] | None
) -> BacktestReport:
    spec = plan.spec
    figures = build_report(result, lookahead=lookahead)
    warnings: list[str] = figures.pop("warnings")
    del figures["equity"]  # in the report itself, beside the other two curves
    if spec.start is not None and (plan.start - spec.start).days > 7:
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
    closed, still_held = trades_and_held(result)
    left_out = max(0, len(closed) + len(still_held) - MOST_TRADES)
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
            index,
            result.equity.to_numpy(dtype=float),
            cast("np.ndarray", benchmark.to_numpy(dtype=float)),
        ),
        warnings=warnings,
        meta=source.meta(),
        engine="paper",
        strategy_version=plan.strategy.version,
        figures=figures,
        run_card=_card(result),
        trades=_trades(closed, still_held)[-MOST_TRADES:],
        trades_left_out=left_out,
    )


def _trades(closed: list[TradeRecord], held: dict[str, Held]) -> list[BacktestTrade]:
    return [
        BacktestTrade(
            symbol=trade.symbol,
            quantity=int(trade.size),
            entry_day=trade.entry_time.date(),
            entry_price=round(trade.entry_price, 2),
            exit_day=trade.exit_time.date(),
            exit_price=round(trade.exit_price, 2),
            charges=round(trade.commission, 2),
            net_profit=round(trade.pnl, 2),
        )
        for trade in closed[-MOST_TRADES:]
    ] + [
        BacktestTrade(
            symbol=symbol,
            quantity=quantity,
            entry_day=since.date(),
            entry_price=round(price, 2),
            exit_day=None,
            exit_price=None,
            charges=round(charges, 2),
            net_profit=None,
        )
        for symbol, (quantity, price, charges, since) in sorted(held.items())
    ]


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
