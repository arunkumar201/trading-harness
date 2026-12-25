from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest
from harness.charges import BROKERAGE, broker_charges
from harness.market import SyntheticProvider
from harness.research import (
    BacktestSpec,
    dated_costs,
    factor_ic,
    factor_ids,
    load_factor,
    rebalance_weights,
    run_backtest,
    simulate,
)
from harness.testing import FrameProvider, frame
from harness.tools import ToolError
from oq_backtest import backtest
from oq_backtest.costs import compute_costs, resolve_config
from pydantic import ValidationError


def noise(rows: int = 400, names: int = 8, seed: int = 1) -> pd.DataFrame:
    steps = np.random.default_rng(seed).normal(0.0003, 0.015, (rows, names))
    return frame(100 * np.exp(np.cumsum(steps, axis=0)))


def test_default_report(demo: SyntheticProvider) -> None:
    report = run_backtest(demo, BacktestSpec())
    text = json.dumps(report.model_dump(mode="json"), allow_nan=False)
    assert "NaN" not in text
    numbers = report.metrics
    assert numbers.gross_cagr > numbers.net_cagr
    assert numbers.cost_drag > 0
    assert numbers.total_cost_inr == pytest.approx(sum(report.costs.model_dump().values()), abs=0.1)
    assert numbers.final_net_value == report.equity[-1].net
    assert numbers.net_max_drawdown < 0
    assert any("made up" in w for w in report.warnings)
    assert any("today's list" in w for w in report.warnings)
    assert report.folds
    assert all(a.test_end < b.test_start for a, b in zip(report.folds, report.folds[1:]))  # noqa: B905


@pytest.mark.parametrize("strategy", ["momentum", "mean_reversion"])
def test_future_prices_never_change_the_past(strategy: str) -> None:
    close = noise()
    changed = close.copy()
    changed.iloc[300:] *= np.random.default_rng(5).uniform(0.5, 2, changed.iloc[300:].shape)
    spec = BacktestSpec(strategy=strategy, lookback=20, top_n=2, rebalance_days=5)
    before = run_backtest(FrameProvider(close), spec).equity
    after = run_backtest(FrameProvider(changed), spec).equity
    cut = next(i for i, p in enumerate(before) if p.date == close.index[300].date())
    assert before[:cut] == after[:cut]
    assert before[cut:] != after[cut:]


def test_a_start_too_close_to_the_end_blames_the_start_and_not_the_lookback() -> None:
    close = noise()
    late = close.index[-5].date()
    with pytest.raises(ToolError, match=f"only 5 sessions of prices from {late}.*earlier start"):
        run_backtest(FrameProvider(close), BacktestSpec(lookback=20, start=late))


def test_planted_next_day_jump_is_not_captured() -> None:
    """Every fourth session one stock rises 2%, and jumps 5% the session after.

    Only someone who trades at the same close the signal came from could earn the jump.
    """
    rows, names = 300, 6
    returns = np.zeros((rows, names))
    tells = np.arange(5, rows - 1, 4)
    returns[tells, np.arange(len(tells)) % names] = 0.02
    returns[tells + 1, np.arange(len(tells)) % names] = 0.05
    provider = FrameProvider(frame(100 * np.cumprod(1 + returns, axis=0)))
    spec = BacktestSpec(lookback=2, top_n=1, rebalance_days=4, costs="zero", slippage_bps=0)

    def growth(lag: int) -> float:
        # Start so that every signal is read on the session of the 2% rise.
        start = provider.close.index[5 + lag].date()
        report = run_backtest(provider, spec.model_copy(update={"start": start}), execution_lag=lag)
        return report.equity[-1].net / spec.initial_capital

    assert growth(0) > 1.05 ** (len(tells) - 1)
    assert growth(1) < 1.2


def test_matches_upstream_engine_when_weights_cannot_drift() -> None:
    close = noise(200, 4)
    rows = np.arange(0, 200, 10)
    targets = np.eye(4)[np.arange(len(rows)) % 4]
    upstream = resolve_config("full_service")  # its fixed rates, to compare the engines alone
    ours = simulate(
        close.to_numpy(),
        rows,
        targets,
        capital=1e6,
        days=[day.date() for day in close.index],
        costs=lambda day, buys, sells: compute_costs(buys, sells, upstream).as_dict(),
        slippage_bps=5,
    )
    signals = pd.DataFrame(np.repeat(targets, 10, axis=0), index=close.index, columns=close.columns)
    theirs = backtest(signals, close, costs="full_service", slippage=5, initial_capital=1e6)
    np.testing.assert_allclose(ours.net, theirs.net_equity, rtol=1e-12)
    np.testing.assert_allclose(ours.gross, theirs.gross_equity, rtol=1e-12)
    assert sum(ours.costs.values()) == pytest.approx(theirs.costs["total"].sum())


@pytest.mark.parametrize("broker", [*BROKERAGE, "zero"])
@pytest.mark.parametrize("day", [date(2023, 5, 2), date(2024, 6, 3), date(2026, 12, 21)])
def test_a_trade_costs_what_the_paper_account_charges(broker: str, day: date) -> None:
    value = Decimal(250_000)
    for side, buys, sells in (("BUY", [250_000.0], [0.0]), ("SELL", [0.0], [250_000.0])):
        quick = dated_costs(broker)(day, np.array(buys), np.array(sells))
        paper = broker_charges(day, side, value, broker)  # type: ignore[arg-type]  # a side
        assert sum(quick.values()) == pytest.approx(float(paper.total), abs=0.02)


def test_equal_weight_pays_for_rebalancing() -> None:
    provider = FrameProvider(noise())
    held = run_backtest(provider, BacktestSpec(strategy="equal_weight", rebalance_days=252))
    churned = run_backtest(provider, BacktestSpec(strategy="equal_weight", rebalance_days=5))
    assert churned.metrics.annual_turnover > held.metrics.annual_turnover > 0
    assert churned.metrics.total_cost_inr > held.metrics.total_cost_inr
    assert all(p.net == p.benchmark for p in churned.equity)


def test_weights_pick_winners_and_skip_missing() -> None:
    close = frame({"A": [1, 1, 3], "B": [1, 1, 2], "C": [float("nan"), 1, 9]})
    rows = np.array([2])
    spec = BacktestSpec(lookback=2, top_n=1)
    assert rebalance_weights(spec, close, rows)[0].tolist() == [[1, 0, 0]]
    losers = spec.model_copy(update={"strategy": "mean_reversion"})
    assert rebalance_weights(losers, close, rows)[0].tolist() == [[0, 1, 0]]


def test_halted_and_late_listed_stocks_stay_finite() -> None:
    close = noise()
    close.iloc[200:230, 0] = np.nan
    close.iloc[:150, 1] = np.nan
    report = run_backtest(FrameProvider(close), BacktestSpec(lookback=20, top_n=8))
    json.dumps(report.model_dump(mode="json"), allow_nan=False)
    assert any("missing prices" in w for w in report.warnings)


def test_start_is_respected_and_uses_earlier_prices() -> None:
    provider = FrameProvider(noise())
    start = provider.close.index[200].date()
    report = run_backtest(provider, BacktestSpec(lookback=126, start=start))
    assert report.equity[0].date == start
    assert any("less than a year" in w for w in report.warnings)


def test_bad_requests() -> None:
    provider = FrameProvider(noise(60))
    with pytest.raises(ToolError, match="shorter lookback"):
        run_backtest(provider, BacktestSpec())
    with pytest.raises(ValidationError):
        BacktestSpec(start=date(2025, 1, 2), end=date(2025, 1, 1))
    with pytest.raises(ValidationError):
        BacktestSpec(costs="made_up")


def test_backtest_periods_follow_each_other_after_the_first_half_year() -> None:
    report = run_backtest(FrameProvider(frame(np.linspace(100, 200, 500))), BacktestSpec())
    days = [point.date for point in report.equity]
    starts = range(126, len(days) - 62, 63)
    assert len(starts) >= 3
    assert [(f.test_start, f.test_end) for f in report.folds] == [
        (days[lo], days[lo + 62]) for lo in starts
    ]


def test_factor_ic_finds_a_planted_signal() -> None:
    """roc5 is past price over price, so a market that slowly reverts gives it a positive IC."""
    steps = np.random.default_rng(3).normal(0, 0.02, (500, 12))
    level = pd.DataFrame(steps).ewm(alpha=0.2, adjust=False).mean().to_numpy()
    provider = FrameProvider(frame(100 * np.exp(5 * level)))
    report = factor_ic(provider, "roc5", horizon=5)
    assert report.ic_mean > 0.1
    assert report.t_stat_non_overlapping > 5


def test_factor_ic_overlap_is_not_counted_as_evidence(demo: SyntheticProvider) -> None:
    report = factor_ic(demo, "qlib158_roc20", horizon=20)
    assert report.observations > 15 * report.observations_non_overlapping
    assert abs(report.t_stat_non_overlapping) < 3
    json.dumps(report.model_dump(mode="json"), allow_nan=False)


def test_factor_registry_only_loads_known_names(demo: SyntheticProvider) -> None:
    assert len(factor_ids()) == 154
    for bad in ("os", "../roc5", "qlib158", ""):
        with pytest.raises(ToolError):
            load_factor(bad)
    for factor in factor_ids():
        assert callable(load_factor(factor).compute)
