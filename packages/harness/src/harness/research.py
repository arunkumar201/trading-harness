"""Quick backtests and factor tests, worked out with arrays, that don't flatter the strategy.

The quick backtest is for trying ideas. It holds parts of shares and knows no orders, risk limits
or ledger, so run a strategy through ``harness_backtest`` before you trust it. That package's README
lists what makes the two differ.

Built on ``oq_backtest``: its slippage and metrics. The charges come from ``harness.charges``, as
in the paper account, so a trade costs the same in both. Two things are stricter here:

* A signal from session ``t``'s close trades at the close of ``t + 1``. Upstream trades at the same
  close it used for the signal.
* Between rebalances the share counts stay fixed and weights drift. Upstream's engine resets the
  weights every day without charging for it, which hides turnover and makes an equal-weight
  benchmark free. When weights can't drift (one stock held), both give the same numbers.
"""

from __future__ import annotations

import importlib
import math
import pkgutil
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from typing import Any, Literal, Self, cast

import numpy as np
import pandas as pd
from oq_backtest import metrics
from oq_backtest.slippage import resolve_slippage
from pydantic import BaseModel, Field, model_validator
from vibe_factors.analysis import compute_ic_series
from vibe_factors.zoo import qlib158

from harness.charges import BROKERAGE, NoRates, earliest_day, rates_on, starts_late
from harness.domain import US_EXCHANGES
from harness.market import DataMeta, MarketDataProvider, Panel
from harness.money import Rupees
from harness.tools import ToolError, ToolInput

COST_ITEMS = ("brokerage", "stt", "exchange", "sebi", "gst", "stamp_duty", "dp", "slippage")
FOLD_TRAIN, FOLD_TEST = 126, 63
MIN_SESSIONS = 20
SHORT_WINDOW = 252
FEW_TRADES = 30


class StrategySpec(ToolInput):
    """A strategy and the period to test it on. How the charges are chosen is up to the test."""

    strategy: Literal["momentum", "mean_reversion", "equal_weight"] = Field(
        default="momentum",
        description="momentum buys the past winners, mean_reversion buys the past losers, "
        "equal_weight holds every stock.",
    )
    symbols: list[str] | None = Field(
        default=None, description="Stocks to choose from. Leave empty for the whole universe."
    )
    start: date | None = Field(default=None, description="First day to trade, YYYY-MM-DD.")
    end: date | None = Field(default=None, description="Last day, YYYY-MM-DD.")
    lookback: int = Field(
        default=126, ge=2, le=756, description="Sessions of past return used to rank the stocks."
    )
    top_n: int = Field(default=5, ge=1, le=200, description="How many stocks to hold.")
    rebalance_days: int = Field(
        default=21, ge=1, le=252, description="Sessions between rebalances."
    )
    initial_capital: float = Field(
        default=1_000_000, ge=10_000, le=1e12, description="Starting money in INR."
    )
    slippage_bps: float = Field(
        default=5, ge=0, le=500, description="Price lost on each trade, in hundredths of a percent."
    )

    @model_validator(mode="after")
    def _dates_in_order(self) -> Self:
        if self.start and self.end and self.start >= self.end:
            raise ValueError("start must be before end")
        return self


class BacktestSpec(StrategySpec):
    """What to backtest. Long only, equal weight across the chosen stocks."""

    costs: Literal["zerodha", "upstox", "fyers", "dhan", "full_service", "zero"] = Field(
        default="zerodha", description="Broker whose delivery charges apply. zero turns them off."
    )


class BacktestMetrics(BaseModel):
    """Rates are fractions (0.12 is 12%). ``None`` means it can't be worked out."""

    net_cagr: float | None
    gross_cagr: float | None
    net_sharpe: float | None
    net_max_drawdown: float | None
    annual_turnover: float | None
    cost_drag: float | None
    total_cost_inr: float | None
    final_net_value: float | None


class CostTotals(BaseModel):
    brokerage: float
    stt: float
    exchange: float
    sebi: float
    gst: float
    stamp_duty: float
    slippage: float
    dp: float = Field(default=0.0, description="The depository charge on sales.")


class EquityPoint(BaseModel):
    date: date
    gross: float | None
    net: float | None
    benchmark: float | None


class FoldReport(BaseModel):
    fold: int
    test_start: date
    test_end: date
    net_return: float | None
    benchmark_return: float | None
    net_sharpe: float | None


class BacktestTrade(BaseModel):
    """Shares bought and, unless they were still held at the end, sold again.

    A holding that is sold in parts gives one trade for each sale. Prices are per share as the paper
    account filled them, after slippage. ``entry_price`` is the average of the buys, to the paisa,
    in the shares of the exit when a split or bonus came between. The cash paid for a part of a
    share then is in no trade, only in ``BacktestReport.closed_profit``.
    """

    symbol: str
    quantity: int
    entry_day: date = Field(description="The day of the first buy.")
    entry_price: Rupees
    exit_day: date | None = Field(description="None while the shares were still held at the end.")
    exit_price: Rupees | None
    charges: Rupees = Field(description="Of the sale and the buys of its shares.")
    net_profit: Rupees | None = Field(
        description="What the sale made, with ``charges`` taken off. None without an exit."
    )


class BacktestReport(BaseModel):
    """``folds`` cover only the test windows of a walk-forward split.

    The strategies have fixed settings, so nothing is fitted in the training windows. If someone
    picks settings by looking at these folds, they stop being out-of-sample.

    ``engine`` says who worked it out: ``quick`` is :func:`run_backtest` here, and ``paper`` is
    ``harness_backtest``, which sends whole-share orders through the paper account. Their numbers
    differ, so don't compare one with the other. Only ``paper`` fills in what follows it.

    ``trades`` are in the order they ended, those still held last. A long list keeps its newest, and
    ``trades_left_out`` counts the others. ``closed_profit`` is what the account made on the shares
    it gave up, after their charges: the ``net_profit`` of every closed trade, listed or not, and
    the gain or loss on parts of a share paid in cash at a split or bonus. So it need not equal the
    sum of the listed ``net_profit``.
    """

    spec: BacktestSpec
    metrics: BacktestMetrics
    costs: CostTotals
    equity: list[EquityPoint]
    folds: list[FoldReport]
    warnings: list[str]
    meta: DataMeta
    engine: Literal["quick", "paper"] = "quick"
    strategy_version: int | None = None
    figures: dict[str, Any] | None = None
    run_card: dict[str, Any] | None = None
    trades: list[BacktestTrade] | None = None
    trades_left_out: int = 0
    closed_profit: Rupees | None = None


@dataclass(frozen=True, slots=True)
class Simulation:
    """One simulated portfolio. Curves hold the value after each session's trades."""

    gross: np.ndarray
    net: np.ndarray
    costs: dict[str, float]
    turnover: float
    trades: int


def _finite(value: float, digits: int = 6) -> float | None:
    value = float(value)
    return round(value, digits) if math.isfinite(value) else None


def rebalance_weights(
    spec: BacktestSpec, close: pd.DataFrame, rows: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Target weights for the signal ``rows`` of ``close``: (strategy, equal-weight benchmark).

    Row ``i`` reads prices at row ``i`` and ``lookback`` rows before it, nothing later.
    """
    values = close.to_numpy(dtype=float)
    now = values[rows]
    listed = np.isfinite(now)
    benchmark = _equal_split(listed)
    if spec.strategy == "equal_weight":
        return benchmark, benchmark
    past = values[rows - spec.lookback]
    with np.errstate(divide="ignore", invalid="ignore"):
        score = now / past - 1.0
    usable = np.isfinite(score)
    if spec.strategy == "momentum":
        score = -score
    ranks = np.argsort(np.argsort(np.where(usable, score, np.inf), axis=1, kind="stable"), axis=1)
    return _equal_split(usable & (ranks < spec.top_n)), benchmark


def _equal_split(chosen: np.ndarray) -> np.ndarray:
    held = chosen.sum(axis=1, keepdims=True)
    return cast("np.ndarray", np.divide(chosen, held, out=np.zeros(chosen.shape), where=held > 0))


Costs = Callable[[date, np.ndarray, np.ndarray], Mapping[str, float]]
"""The charges, by item, for rupees bought and sold of each stock on a day."""


def dated_costs(broker: str) -> Costs:
    """NSE's delivery charges of each day, plus the brokerage of ``broker``. ``zero`` has none."""
    if broker == "zero":
        return lambda day, buys, sells: {}
    brokerage_rate = float(BROKERAGE[broker])

    def costs(day: date, buys: np.ndarray, sells: np.ndarray) -> Mapping[str, float]:
        rates = rates_on(day)
        bought, sold = float(buys.sum()), float(sells.sum())
        value = bought + sold
        brokerage = value * brokerage_rate
        exchange, sebi = value * float(rates.exchange), value * float(rates.sebi)
        return {
            "brokerage": brokerage,
            "stt": bought * float(rates.stt_buy) + sold * float(rates.stt_sell),
            "exchange": exchange,
            "sebi": sebi,
            "gst": (brokerage + exchange + sebi) * float(rates.gst),
            "stamp_duty": bought * float(rates.stamp_buy),
            "dp": int(np.count_nonzero(sells)) * float(rates.dp_per_sell),
        }

    return costs


def simulate(
    close: np.ndarray,
    trade_rows: np.ndarray,
    targets: np.ndarray,
    *,
    capital: float,
    days: Sequence[date],
    costs: Costs,
    slippage_bps: float,
) -> Simulation:
    """Trade to ``targets[k]`` at the close of row ``trade_rows[k]``, then hold the shares.

    ``days`` are the days of the rows, for the charges of each.

    ``close`` must have no gaps in stocks that are held. Rows before the first trade stay in cash.
    """
    slip = resolve_slippage(slippage_bps)
    rows, names = close.shape
    prices = np.where(np.isfinite(close), close, 1.0)  # unlisted stocks always have weight 0
    gross = np.full(rows, capital, dtype=float)
    net = np.full(rows, capital, dtype=float)
    totals = dict.fromkeys(COST_ITEMS, 0.0)
    held = np.zeros(names)
    gross_value = net_value = capital
    traded_share = 0.0
    trades = 0
    symbols = pd.RangeIndex(names)
    unused_date = date.min  # fixed-bps slippage ignores the date

    for k, row in enumerate(trade_rows):
        change = targets[k] - held
        change[np.abs(change) < 1e-12] = 0.0
        buys, sells = np.clip(change, 0, None) * net_value, np.clip(-change, 0, None) * net_value
        charges = dict.fromkeys(COST_ITEMS, 0.0) | dict(costs(days[row], buys, sells))
        charges["slippage"] = slip.slippage_cost(unused_date, symbols, buys, sells)
        for item in COST_ITEMS:
            totals[item] += charges[item]
        net_value -= sum(charges[item] for item in COST_ITEMS)
        trades += int(np.count_nonzero(change))
        if k:  # the first purchase isn't turnover
            traded_share += float(np.abs(change).sum()) / 2.0

        stop = int(trade_rows[k + 1]) if k + 1 < len(trade_rows) else rows - 1
        growth = prices[row : stop + 1] / prices[row]
        value = (1.0 - targets[k].sum()) + growth @ targets[k]
        gross[row : stop + 1] = gross_value * value
        net[row : stop + 1] = net_value * value
        gross_value, net_value = gross[stop], net[stop]
        held = targets[k] * growth[-1] / value[-1]

    years = max(rows - 1, 1) / metrics.DAYS_PER_YEAR
    return Simulation(gross, net, totals, traded_share / years, trades)


def run_backtest(
    provider: MarketDataProvider, spec: BacktestSpec, *, execution_lag: int = 1
) -> BacktestReport:
    """Run ``spec`` and report results after Indian charges and slippage.

    ``execution_lag`` is how many sessions after the signal's close the trade happens. 0 trades at
    the very close the signal was read from, which is not achievable; it exists for tests.
    """
    if execution_lag < 0:
        raise ValueError("execution_lag can't be negative")
    meta = provider.meta()
    raw = _load_close(provider, spec)
    warmup = 0 if spec.strategy == "equal_weight" else spec.lookback
    first_trade = warmup + execution_lag
    if spec.start is not None:
        first_trade = max(first_trade, int(raw.index.searchsorted(pd.Timestamp(spec.start))))
    asked, first_trade = first_trade, max(first_trade, _first_charged(raw, spec))
    if len(raw) - first_trade < MIN_SESSIONS:
        if first_trade > asked:
            raise ToolError(
                f"There are only {max(len(raw) - first_trade, 0)} sessions of prices from "
                f"{earliest_day()} on, and no charge rates before it. A test needs at least "
                f"{MIN_SESSIONS}."
            )
        if first_trade > warmup + execution_lag:
            raise ToolError(
                f"There are only {max(len(raw) - first_trade, 0)} sessions of prices from "
                f"{spec.start} on. A test needs at least {MIN_SESSIONS}. Pick an earlier start."
            )
        raise ToolError(
            f"There are only {len(raw)} sessions of prices here. A lookback of {warmup} needs at "
            f"least {first_trade + MIN_SESSIONS}. Use a shorter lookback or more history."
        )

    # A halted stock keeps its last price, so the move on its return is counted, not lost.
    filled = raw.ffill()
    trade_rows = np.arange(first_trade, len(raw), spec.rebalance_days)
    targets, equal = rebalance_weights(spec, raw, trade_rows - execution_lag)
    if not targets.any():
        raise ToolError("No stock had enough price history to trade in this window.")

    window = filled.iloc[first_trade:]
    run_args: dict[str, Any] = {
        "capital": spec.initial_capital,
        "days": cast("pd.DatetimeIndex", window.index).date,
        "costs": dated_costs(spec.costs),
        "slippage_bps": spec.slippage_bps,
    }
    prices = window.to_numpy(dtype=float)
    result = simulate(prices, trade_rows - first_trade, targets, **run_args)
    benchmark = (
        result
        if spec.strategy == "equal_weight"
        else simulate(prices, trade_rows - first_trade, equal, **run_args)
    )

    index = cast("pd.DatetimeIndex", window.index)
    equity = [
        EquityPoint(date=d, gross=_finite(g, 2), net=_finite(n, 2), benchmark=_finite(b, 2))
        for d, g, n, b in zip(index.date, result.gross, result.net, benchmark.net, strict=True)
    ]
    return BacktestReport(
        spec=spec,
        metrics=_metrics(result, spec.initial_capital),
        costs=CostTotals(**{k: round(v, 2) for k, v in result.costs.items()}),
        equity=equity,
        folds=fold_reports(index, result.net, benchmark.net),
        warnings=_warnings(
            provider, spec, raw, filled, first_trade, result.trades, late=first_trade > asked
        ),
        meta=meta,
    )


def _first_charged(close: pd.DataFrame, spec: BacktestSpec) -> int:
    """The first row whose trades can be charged."""
    if spec.costs == "zero":
        return 0
    if any(str(symbol).partition(":")[0] in US_EXCHANGES for symbol in close.columns):
        raise NoRates("This backtest has Indian charges only, so it can't test a US share.")
    days = cast("pd.DatetimeIndex", close.index)
    rates_on(days[-1].date())  # with no rates on the last day there are none on any
    return int(days.searchsorted(pd.Timestamp(earliest_day())))


def _load_close(provider: MarketDataProvider, spec: BacktestSpec) -> pd.DataFrame:
    symbols = spec.symbols or [i.symbol for i in provider.instruments()]
    if not symbols:
        raise ToolError("There are no stocks to test.")
    # Rows before `start` are kept: the first signal needs them.
    close = provider.panel(symbols, end=spec.end)["close"]
    if close.empty:
        raise ToolError("There are no prices in that date range.")
    return close.where(np.isfinite(close) & (close > 0))


def _metrics(result: Simulation, capital: float) -> BacktestMetrics:
    gross, net = _with_start(result.gross, capital), _with_start(result.net, capital)
    gross_cagr, net_cagr = metrics.cagr(gross), metrics.cagr(net)
    return BacktestMetrics(
        net_cagr=_finite(net_cagr),
        gross_cagr=_finite(gross_cagr),
        net_sharpe=_finite(metrics.sharpe(net.pct_change().dropna()), 4),
        net_max_drawdown=_finite(metrics.max_drawdown(net)),
        annual_turnover=_finite(result.turnover, 4),
        cost_drag=_finite(gross_cagr - net_cagr),
        total_cost_inr=_finite(sum(result.costs.values()), 2),
        final_net_value=_finite(result.net[-1], 2),
    )


def _with_start(curve: np.ndarray, capital: float) -> pd.Series[float]:
    """Put the starting money in front, so the first purchase's costs count."""
    return cast("pd.Series[float]", pd.Series(np.r_[capital, curve]))


def fold_reports(
    index: pd.DatetimeIndex, net: np.ndarray, benchmark: np.ndarray
) -> list[FoldReport]:
    """Back-to-back test periods. The settings are fixed, so there is nothing to train or purge."""
    out = []
    for fold, lo in enumerate(range(FOLD_TRAIN, len(index) - FOLD_TEST + 1, FOLD_TEST)):
        days = index[lo : lo + FOLD_TEST]
        curve = pd.Series(net[lo - 1 : lo + FOLD_TEST])
        base = benchmark[lo - 1 : lo + FOLD_TEST]
        out.append(
            FoldReport(
                fold=fold,
                test_start=days[0].date(),
                test_end=days[-1].date(),
                net_return=_finite(curve.iloc[-1] / curve.iloc[0] - 1.0),
                benchmark_return=_finite(base[-1] / base[0] - 1.0),
                net_sharpe=_finite(metrics.sharpe(curve.pct_change().dropna()), 4),
            )
        )
    return out


def _warnings(
    provider: MarketDataProvider,
    spec: BacktestSpec,
    raw: pd.DataFrame,
    filled: pd.DataFrame,
    first_trade: int,
    trades: int,
    late: bool,
) -> list[str]:
    out = []
    if provider.synthetic:
        out.append("These prices are made up. The result says nothing about a real market.")
    else:
        out += provider.meta().issues
    out.append(
        "The stock list is today's list, used for the whole period. With real data that leaves out "
        "companies that failed or were delisted, which makes results look better."
    )
    if trades < FEW_TRADES:
        out.append(f"Only {trades} trades were made, too few to tell skill from luck.")
    sessions = len(raw) - first_trade
    if sessions < SHORT_WINDOW:
        out.append(f"The test covers {sessions} sessions, less than a year.")
    first_day = cast("pd.Timestamp", raw.index[first_trade]).date()
    if late:
        out.append(starts_late(first_day))
    elif spec.start is not None and (first_day - spec.start).days > 7:
        out.append(f"Trading starts on {first_day}, because earlier prices are needed to rank.")
    gaps = int((raw.isna() & filled.notna()).to_numpy()[first_trade:].sum())
    if gaps:
        out.append(f"{gaps} missing prices were filled with the last known price.")
    if spec.costs == "zero" or spec.slippage_bps == 0:
        out.append("Some trading costs are turned off, so the net result is too good.")
    return out


# --- factors ----------------------------------------------------------------------------------


_AVERAGE_OVER = 60  # sessions


class FactorICReport(BaseModel):
    """How well a factor ranked stocks by their next return.

    ``t_stat`` treats every day as independent. With a horizon above one day the returns overlap,
    so it is too high. ``t_stat_non_overlapping`` uses every ``horizon``-th day; trust that one.
    """

    factor: str
    themes: list[str]
    formula: str
    horizon: int
    ic_mean: float | None
    ic_std: float | None
    ic_ir: float | None
    ic_positive_ratio: float | None
    observations: int
    t_stat: float | None
    observations_non_overlapping: int
    t_stat_non_overlapping: float | None
    stocks: int
    warnings: list[str]
    meta: DataMeta


class FactorDay(BaseModel):
    """How the factor ranked the stocks on one day, and on average over the sessions up to it."""

    date: date
    ic: float
    average: float | None


class FactorTest(BaseModel):
    """A factor test with its days, for the screen that draws them."""

    report: FactorICReport
    coverage: float
    """The share of stocks and days that have a value, from 0 to 1."""
    days: list[FactorDay]


@lru_cache(maxsize=1)
def factor_ids() -> tuple[str, ...]:
    """Every Alpha158 factor that can be asked for, such as ``roc20``."""
    names = [m.name for m in pkgutil.iter_modules(qlib158.__path__)]
    return tuple(sorted(names, key=lambda n: [int(p) if p.isdigit() else p for p in _split(n)]))


def _split(name: str) -> list[str]:
    return [p for p in re.split(r"(\d+)", name) if p]


def load_factor(factor: str) -> Any:
    """The factor's module. Only names from :func:`factor_ids` are ever imported."""
    name = factor.strip().lower().removeprefix("qlib158_")
    if name not in factor_ids():
        raise ToolError(
            f"There is no factor named {factor}. Examples: roc20, ma60, std20, rsv10, vma5."
        )
    return importlib.import_module(f"{qlib158.__name__}.{name}")


def factor_ic(
    provider: MarketDataProvider,
    factor: str,
    *,
    horizon: int = 5,
    symbols: list[str] | None = None,
    start: date | None = None,
    end: date | None = None,
) -> FactorICReport:
    """Rank correlation between a factor and the return that followed.

    The factor is read at the close of ``t``. The return runs from the close of ``t + 1`` to the
    close of ``t + 1 + horizon``, so it could have been traded.
    """
    return factor_test(
        provider, factor, horizon=horizon, symbols=symbols, start=start, end=end
    ).report


def factor_test(
    provider: MarketDataProvider,
    factor: str,
    *,
    horizon: int = 5,
    symbols: list[str] | None = None,
    start: date | None = None,
    end: date | None = None,
) -> FactorTest:
    """:func:`factor_ic` with its days and how much data it had."""
    if horizon < 1:
        raise ToolError("The horizon must be at least 1 session.")
    module = load_factor(factor)
    details: dict[str, Any] = module.__alpha_meta__
    names = symbols or [i.symbol for i in provider.instruments()]
    if len(set(names)) < 5:
        raise ToolError("A factor test needs at least 5 stocks.")
    panel: Panel = provider.panel(names, end=end)
    values = module.compute(panel)
    entry = panel["close"].shift(-1)
    forward = panel["close"].shift(-1 - horizon) / entry - 1.0
    if start is not None:
        values = values.loc[pd.Timestamp(start) :]
    ic = compute_ic_series(values.replace([np.inf, -np.inf], np.nan), forward)
    apart = ic.iloc[::horizon]
    if len(apart) < 5:
        raise ToolError(
            f"There is not enough history to test {factor} over {horizon} sessions. "
            "Use a shorter horizon or more history."
        )
    mean, std = float(ic.mean()), float(ic.std())
    warnings = _factor_warnings(provider, len(apart))
    report = FactorICReport(
        factor=str(details["id"]),
        themes=list(details.get("theme", [])),
        formula=str(details.get("formula_latex", "")).replace("\\\\", "\\"),
        horizon=horizon,
        ic_mean=_finite(mean),
        ic_std=_finite(std),
        ic_ir=_finite(mean / std, 4) if std > 0 else None,
        ic_positive_ratio=_finite(float((ic > 0).mean()), 4),
        observations=len(ic),
        t_stat=_t_stat(ic),
        observations_non_overlapping=len(apart),
        t_stat_non_overlapping=_t_stat(apart),
        stocks=panel["close"].shape[1],
        warnings=warnings,
        meta=provider.meta(),
    )
    average = ic.rolling(_AVERAGE_OVER, min_periods=_AVERAGE_OVER // 3).mean()
    return FactorTest(
        report=report,
        coverage=round(float(values.notna().to_numpy().mean()), 4),
        days=[
            FactorDay(date=day.date(), ic=round(float(one), 4), average=_finite(float(mean_to), 4))
            for day, one, mean_to in zip(ic.index, ic, average, strict=True)
        ],
    )


def _t_stat(sample: pd.Series[float]) -> float | None:
    std = float(sample.std())
    return _finite(float(sample.mean()) / std * math.sqrt(len(sample)), 4) if std > 0 else None


def _factor_warnings(provider: MarketDataProvider, independent: int) -> list[str]:
    out = []
    if provider.synthetic:
        out.append("These prices are made up. The result says nothing about a real market.")
    if independent < FEW_TRADES:
        out.append(f"Only {independent} non-overlapping periods, too few to be sure of anything.")
    out.append(
        f"{len(factor_ids())} factors can be tested here. Try enough of them and some will look "
        "good by chance."
    )
    return out


__all__ = [
    "BacktestMetrics",
    "BacktestReport",
    "BacktestSpec",
    "FactorDay",
    "FactorICReport",
    "FactorTest",
    "StrategySpec",
    "dated_costs",
    "factor_ic",
    "factor_ids",
    "factor_test",
    "fold_reports",
    "load_factor",
    "run_backtest",
    "simulate",
]
