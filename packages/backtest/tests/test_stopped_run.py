"""A run that a risk limit stopped: its figures are about the days it traded."""

import pytest
from harness.market import SyntheticProvider
from harness.paper import RiskLimits
from harness.research import BacktestReport, BacktestSpec
from harness_backtest import RankedStrategy, RunResult, build_report, run_backtest, run_spec
from harness_backtest.metrics import measure

SPEC = BacktestSpec(lookback=60)


@pytest.fixture(scope="module")
def stopped(source: SyntheticProvider) -> RunResult:
    limits = RiskLimits(max_drawdown_pct=3)
    result = run_backtest(source, RankedStrategy(SPEC), limits=limits)
    assert result.stopped_on is not None
    assert result.stopped_on < result.equity.index[-1].date()
    return result


def test_the_headline_figures_end_on_the_day_it_stopped(stopped: RunResult) -> None:
    report = build_report(stopped)
    traded = stopped.equity.loc[: str(stopped.stopped_on)]
    assert report["to"] == str(stopped.stopped_on)
    assert report["sessions"] == len(traded)
    expected = measure(traded, stopped.starting_cash).values
    assert {k: report["metrics"][k] for k in expected} == expected
    assert report["metrics"]["final_value"] == pytest.approx(traded.iloc[-1])


def test_the_whole_period_stands_beside_them_with_its_dates(stopped: RunResult) -> None:
    report = build_report(stopped)
    whole = report["whole_period"]
    assert (whole["from"], whole["to"]) == (report["from"], str(stopped.equity.index[-1].date()))
    assert whole["sessions"] == len(stopped.equity) == len(report["equity"])
    expected = measure(stopped.equity, stopped.starting_cash).values
    assert {k: whole["metrics"][k] for k in expected} == expected
    # The same trades, so the same costs over a longer time.
    assert whole["metrics"]["costs_inr"] == report["metrics"]["costs_inr"]
    assert whole["metrics"]["annual_turnover"] < report["metrics"]["annual_turnover"]
    warning = next(w for w in report["warnings"] if "stopped trading" in w)
    assert f"{whole['sessions'] - report['sessions']} sessions" in warning


def test_a_run_that_was_not_stopped_has_one_period(source: SyntheticProvider) -> None:
    limits = RiskLimits(max_drawdown_pct=90, max_daily_loss=900_000)
    result = run_backtest(source, RankedStrategy(SPEC), limits=limits)
    assert result.stopped_on is None
    report = build_report(result)
    assert report["whole_period"] is None
    assert report["to"] == str(result.equity.index[-1].date())


def test_the_app_report_uses_the_traded_days() -> None:
    report: BacktestReport = run_spec(SyntheticProvider(), BacktestSpec())
    assert report.figures is not None
    stopped_on = report.figures["stopped_on"]
    assert stopped_on is not None
    whole = report.figures["whole_period"]
    at_stop = next(p for p in report.equity if str(p.date) == stopped_on)
    assert report.metrics.final_net_value == pytest.approx(at_stop.net, abs=0.01)
    assert report.metrics.net_cagr == report.figures["metrics"]["annual_return"]
    assert report.metrics.net_cagr != whole["metrics"]["annual_return"]
    assert str(report.equity[-1].date) == whole["to"]  # the curve still shows every day
    assert all(str(fold.test_end) <= stopped_on for fold in report.folds)
