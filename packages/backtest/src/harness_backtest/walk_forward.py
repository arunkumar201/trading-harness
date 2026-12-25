"""Choose settings on one period and judge them on the next, again and again, in order.

A setting picked because it did best on some prices proves nothing about those prices. Here each
test period comes after the prices that its setting was chosen on, and is tested once.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

import pandas as pd
from harness.market import MarketDataProvider
from harness.strategy import Strategy

from harness_backtest.engine import RunResult, run_backtest
from harness_backtest.metrics import Figures, measure
from harness_backtest.replay import charged, sessions


@dataclass(frozen=True, slots=True)
class Period:
    train: tuple[date, date]
    test: tuple[date, date]
    chosen: str
    train_sharpe: Mapping[str, float | None]  # of every choice
    result: RunResult  # of the chosen one, on the test period only


@dataclass(frozen=True, slots=True)
class WalkForward:
    periods: list[Period]
    figures: Figures
    """Of the test periods, one after the other. Each starts in cash and buys again."""
    benchmark: Figures
    starts_late: bool = False
    """Days that were asked for are left out, since they have no charge rates."""

    def to_state(self) -> dict[str, Any]:
        rows = []
        for p in self.periods:
            tested = measure(p.result.equity, p.result.starting_cash).values
            base = measure((1 + p.result.benchmark).cumprod(), 1.0).values
            rows.append(
                {
                    "train": [day.isoformat() for day in p.train],
                    "test": [day.isoformat() for day in p.test],
                    "chosen": p.chosen,
                    "train_sharpe": dict(p.train_sharpe),
                    "test_sharpe": tested["sharpe"],
                    "test_return": tested["total_return"],
                    "benchmark_return": base["total_return"],
                }
            )
        return {
            "periods": rows,
            "metrics": self.figures.values,
            "benchmark": self.benchmark.values,
            "not_defined": self.figures.not_defined,
            "starts_late": self.starts_late,
        }


def walk_forward(
    source: MarketDataProvider,
    choices: Mapping[str, Callable[[], Strategy]],
    *,
    train: int = 252,
    test: int = 63,
    start: date | None = None,
    end: date | None = None,
    **options: Any,
) -> WalkForward:
    """Test ``choices`` on consecutive periods of ``test`` sessions.

    For each one, every choice runs on the ``train`` sessions before it, and the one with the best
    Sharpe ratio after costs is run on the test period. With one choice nothing is chosen, and this
    only shows it over several periods. ``options`` go to :func:`run_backtest`. A choice makes a new
    strategy each time, so nothing it remembers crosses from one period to another.
    """
    if not choices:
        raise ValueError("there is nothing to choose from")
    if train <= 0 or test <= 0:
        raise ValueError("train and test must be above 0")
    asked = sessions(source, start, end)
    free = options.get("costs") == "zero" and options.get("rules") is None
    index = pd.DatetimeIndex(asked if free else charged(asked))
    periods = []
    for at in range(train, len(index) - test + 1, test):
        learn = index[at - train].date(), index[at - 1].date()
        judge = index[at].date(), index[at + test - 1].date()
        scores: dict[str, float | None] = {}
        for name, make in choices.items():
            seen = run_backtest(source, make(), start=learn[0], end=learn[1], **options)
            scores[name] = measure(seen.equity, seen.starting_cash).values["sharpe"]
        ranked = {name: score for name, score in scores.items() if score is not None}
        chosen = max(ranked, key=ranked.__getitem__) if ranked else next(iter(choices))
        result = run_backtest(source, choices[chosen](), start=judge[0], end=judge[1], **options)
        periods.append(Period(learn, judge, chosen, scores, result))
    if not periods:
        raise ValueError(f"{len(index)} sessions are too few for {train} to train and {test} after")
    returns = [p.result.equity / p.result.starting_cash for p in periods]
    return WalkForward(
        periods,
        measure(_chain(returns), 1.0),
        measure(_chain([(1 + p.result.benchmark).cumprod() for p in periods]), 1.0),
        starts_late=len(index) < len(asked),
    )


def _chain(curves: list[pd.Series[float]]) -> pd.Series[float]:
    """One curve from several that each begin at 1."""
    out, level = [], 1.0
    for curve in curves:
        out.append(curve * level)
        level *= float(curve.iloc[-1])
    return pd.concat(out)
