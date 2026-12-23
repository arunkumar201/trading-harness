"""The figures of a report. One that can't be worked out is ``None``, never a made-up 0.

``Figures.not_defined`` says why, in a sentence.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, cast

import numpy as np
import pandas as pd

from harness_backtest.engine import RunResult

YEAR = 252  # sessions
FLAT = 1e-12  # returns that spread less than this are rounding noise


@dataclass(slots=True)
class Figures:
    values: dict[str, float | None] = field(default_factory=dict)
    not_defined: dict[str, str] = field(default_factory=dict)

    def put(self, name: str, value: float | None, otherwise: str = "") -> None:
        if value is not None and math.isfinite(value):
            self.values[name] = value if isinstance(value, int) else round(float(value), 6)
            return
        self.values[name] = None
        self.not_defined[name] = otherwise or "The numbers behind it are too large or missing."


def daily_returns(equity: pd.Series[float], start: float) -> np.ndarray:
    """The first one is measured from the starting money, so the first day's costs count."""
    values = np.r_[start, equity.to_numpy(dtype=float)]
    return cast("np.ndarray", values[1:] / values[:-1] - 1.0)


def measure(equity: pd.Series[float], start: float) -> Figures:
    """Return and risk of one curve that began with ``start`` before its first session."""
    out = Figures()
    if start <= 0 or not len(equity) or not (equity > 0).all():
        why = "It needs a curve that stays above 0."
        for name in (
            "total_return",
            "annual_return",
            "volatility",
            "sharpe",
            "max_drawdown",
            "drawdown_sessions",
        ):
            out.put(name, None, why)
        return out
    returns = daily_returns(equity, start)
    growth = float(equity.iloc[-1]) / start
    out.put("total_return", growth - 1)
    out.put("annual_return", _power(growth, YEAR / len(equity)))
    spread = float(returns.std(ddof=1)) if len(returns) > 1 else None
    out.put(
        "volatility",
        None if spread is None else spread * math.sqrt(YEAR),
        "It needs two sessions or more.",
    )
    out.put(
        "sharpe",
        float(returns.mean()) / spread * math.sqrt(YEAR) if spread and spread > FLAT else None,
        "The value moved by the same amount every day, or not at all, so there is no risk to "
        "divide by.",
    )
    values = np.r_[start, equity.to_numpy(dtype=float)]
    below = values / np.maximum.accumulate(values) - 1.0
    out.put("max_drawdown", float(below.min()))
    longest = run = 0
    for under in below < 0:
        run = run + 1 if under else 0
        longest = max(longest, run)
    out.put("drawdown_sessions", longest)
    return out


def _power(growth: float, exponent: float) -> float | None:
    try:
        return float(growth**exponent) - 1
    except OverflowError:
        return None


def costs_by_day(result: RunResult) -> pd.Series[float]:
    """Charges and slippage paid in each session."""
    index = pd.DatetimeIndex(result.equity.index)
    paid = dict.fromkeys(index.date, 0.0)
    for fill in result.fills:
        paid[fill.day] += fill.charges + fill.slippage
    return pd.Series(list(paid.values()), index=index)


def before_costs(result: RunResult) -> pd.Series[float]:
    """The same trades with their charges and slippage given back, and nothing earned on them."""
    return cast("pd.Series[float]", result.equity + costs_by_day(result).cumsum())


def trading(result: RunResult) -> Figures:
    """How much it traded, what that cost and how much of the money was in the market."""
    out = Figures()
    start = result.starting_cash
    costs = float(costs_by_day(result).sum())
    traded = sum(f.price * f.quantity for f in result.fills)
    years = len(result.equity) / YEAR
    # Half of buys and sales together, so replacing every holding once counts as 1.
    out.put("annual_turnover", traded / 2 / float(result.equity.mean()) / years)
    out.put("costs_inr", costs)
    gain = float(result.equity.iloc[-1]) + costs - start
    out.put(
        "cost_share",
        costs / gain if gain > 0 else None,
        "There was no profit before costs for the costs to take a share of.",
    )
    cash = np.empty(len(result.equity))
    balance, entries = start, list(result.ledger)[::-1]
    for i, day in enumerate(pd.DatetimeIndex(result.equity.index).date):
        while entries and entries[-1].session <= day:
            balance += float(entries.pop().postings.get("cash", 0))
        cash[i] = balance
    out.put("exposure", float((1 - cash / result.equity.to_numpy(dtype=float)).mean()))
    return out


def by_stock(result: RunResult) -> dict[str, float]:
    """What each stock made or lost, after its costs. They add up to the run's profit."""
    made: defaultdict[str, float] = defaultdict(float)
    for entry in result.ledger:
        symbol = entry.symbol if entry.fill is None else entry.fill.symbol
        if symbol is not None:
            made[symbol] += float(entry.postings.get("cash", 0))
    for position in result.account.positions:
        made[position.symbol] += float(position.market_value)
    return dict(made)


def by_month(result: RunResult) -> dict[str, float]:
    """What each calendar month made or lost, in rupees."""
    made: defaultdict[str, float] = defaultdict(float)
    before = result.starting_cash
    for day, value in result.equity.items():
        made[f"{day:%Y-%m}"] += value - before
        before = value
    return dict(made)


def by_year(result: RunResult) -> list[dict[str, Any]]:
    """Each calendar year by itself, in order, so that one good year can't hide the others."""
    out = []
    index = pd.DatetimeIndex(result.equity.index)
    start = result.starting_cash
    for year in sorted(set(index.year)):
        inside = index.year == year
        curve, base = result.equity[inside], result.benchmark[inside]
        figures = measure(curve, start)
        out.append(
            {
                "from": curve.index[0].date().isoformat(),
                "to": curve.index[-1].date().isoformat(),
                "sessions": len(curve),
                **{k: figures.values[k] for k in ("total_return", "sharpe", "max_drawdown")},
                "benchmark_return": measure((1 + base).cumprod(), 1.0).values["total_return"],
            }
        )
        start = float(curve.iloc[-1])
    return out
