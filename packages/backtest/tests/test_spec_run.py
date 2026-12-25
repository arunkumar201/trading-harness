"""A spec run through the paper account, with the shape of the quick backtest's report."""

from datetime import date
from decimal import Decimal

import pytest
from harness.charges import BROKERAGE, NoRates, broker_charges
from harness.market import SyntheticProvider
from harness.research import BacktestReport, BacktestSpec
from harness.strategy.registry import StrategyEntry, StrategyRegistry
from harness.testing import FrameProvider, frame
from harness.tools import ToolError
from harness_backtest import RankedStrategy, plan_run, run_spec, spec_run
from oq_backtest.costs import resolve_config

SPEC = BacktestSpec(lookback=60)


@pytest.fixture(scope="module")
def report(source: SyntheticProvider) -> BacktestReport:
    return run_spec(source, SPEC)


def test_the_parts_of_the_report_agree(source: SyntheticProvider, report: BacktestReport) -> None:
    assert (report.engine, report.strategy_version) == ("paper", 1)
    costs = report.costs.model_dump()
    assert report.metrics.total_cost_inr
    assert sum(costs.values()) == pytest.approx(report.metrics.total_cost_inr, abs=0.01)
    assert costs["dp"] > 0 and costs["brokerage"] == 0
    assert report.figures
    last = next(p for p in report.equity if str(p.date) == report.figures["to"])
    assert last.net == report.metrics.final_net_value
    assert last.gross is not None and last.net is not None
    assert last.gross - last.net == pytest.approx(report.metrics.total_cost_inr, abs=0.02)
    assert report.folds and report.figures and report.run_card
    assert BacktestReport.model_validate_json(report.model_dump_json()) == report


def test_the_listed_trades_add_up(source: SyntheticProvider, report: BacktestReport) -> None:
    assert report.trades and report.trades_left_out == 0 and report.figures
    closed = [t for t in report.trades if t.exit_day is not None]
    held = report.trades[len(closed) :]
    assert held and all(t.exit_day is None and t.net_profit is None for t in held)
    assert report.figures["metrics"]["trade_count"] == len(closed) > 0
    assert report.closed_profit == sum(t.net_profit for t in closed if t.net_profit is not None)
    booked = Decimal(str(report.figures["charges_inr"]))
    assert sum(t.charges for t in report.trades) == booked
    # The money at the end is the start, plus the closed trades, plus what the held shares made.
    last = report.equity[-1].date
    closes = source.raw_closes([t.symbol for t in held], start=last, end=last)
    open_profit = sum(
        (Decimal(str(round(closes[t.symbol].iloc[0], 2))) - t.entry_price) * t.quantity - t.charges
        for t in held
    )
    end = Decimal(str(report.equity[-1].net))  # the headline figures can end on a stop day
    half_paise = Decimal("0.005") * sum(t.quantity for t in held)  # of the average prices
    assert abs(end - 1_000_000 - report.closed_profit - open_profit) <= half_paise + Decimal("0.01")


def test_a_long_list_of_trades_keeps_the_newest(
    source: SyntheticProvider, report: BacktestReport, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(spec_run, "MOST_TRADES", 3)
    short = run_spec(source, SPEC)
    assert report.trades and short.trades == report.trades[-3:]
    assert short.trades_left_out == len(report.trades) - 3
    assert short.closed_profit == report.closed_profit  # of all of them


def test_a_report_saved_without_trades_still_reads(report: BacktestReport) -> None:
    saved = report.model_dump(mode="json", exclude={"trades", "trades_left_out", "closed_profit"})
    old = BacktestReport.model_validate(saved)
    assert (old.trades, old.trades_left_out, old.closed_profit) == (None, 0, None)


def test_the_days_before_the_first_ranking_are_not_in_the_result(
    source: SyntheticProvider, report: BacktestReport
) -> None:
    days = source.panel(["ZELQORA"])["close"].index
    assert report.equity[0].date == days[60].date()
    plan = plan_run(source, SPEC)
    assert (plan.start, plan.sessions) == (report.equity[0].date, len(report.equity))
    asked = run_spec(source, SPEC.model_copy(update={"start": days[0].date()}))
    assert any("Trading starts on" in w for w in asked.warnings)


def test_it_tells_how_far_it_is_and_can_be_stopped(source: SyntheticProvider) -> None:
    seen: list[tuple[int, int]] = []

    def tell(done: int, total: int) -> None:
        seen.append((done, total))
        if done == 5:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run_spec(source, SPEC, on_session=tell)
    total = plan_run(source, SPEC).sessions
    assert seen == [(n, total) for n in range(1, 6)]


def test_the_charges_are_those_of_the_broker(
    source: SyntheticProvider, report: BacktestReport
) -> None:
    free = run_spec(source, SPEC.model_copy(update={"costs": "zero", "slippage_bps": 0}))
    assert sum(free.costs.model_dump().values()) == 0
    assert free.equity[-1].net == free.equity[-1].gross
    assert any("Charges are turned off" in w for w in free.warnings)
    assert any("Slippage is turned off" in w for w in free.warnings)
    dear = run_spec(source, SPEC.model_copy(update={"costs": "full_service"}))
    assert dear.costs.brokerage > 0
    assert dear.metrics.total_cost_inr
    assert sum(dear.costs.model_dump().values()) == pytest.approx(
        dear.metrics.total_cost_inr, abs=0.01
    )
    first = [r.equity[1].benchmark for r in (free, report, dear)]
    assert first == sorted(first, key=lambda value: -(value or 0)) and len(set(first)) == 3
    # The same brokerage as the quick backtest.
    for name, rate in BROKERAGE.items():
        assert float(rate) == resolve_config(name).brokerage_rate
    first = broker_charges(date(2023, 4, 1), "BUY", Decimal(100_000), "full_service")
    assert first.brokerage == 500
    with pytest.raises(NoRates):
        broker_charges(date(2020, 1, 1), "BUY", Decimal(100_000), "full_service")


def test_the_same_run_has_the_same_fingerprint(source: SyntheticProvider) -> None:
    first = plan_run(source, SPEC.model_copy(update={"symbols": ["zelqora ", "NIMBRASK"]}))
    again = plan_run(source, SPEC.model_copy(update={"symbols": ["NIMBRASK", "ZELQORA"]}))
    assert first.fingerprint == again.fingerprint
    others = [SPEC, SPEC.model_copy(update={"top_n": 4}), SPEC.model_copy(update={"costs": "dhan"})]
    assert len({first.fingerprint, *(plan_run(source, s).fingerprint for s in others)}) == 4
    newer = StrategyRegistry(StrategyEntry("momentum", v, RankedStrategy) for v in (1, 2))
    assert plan_run(source, SPEC, 1, newer).fingerprint == plan_run(source, SPEC).fingerprint
    assert plan_run(source, SPEC, None, newer).fingerprint != plan_run(source, SPEC).fingerprint


def test_a_large_account_is_told_that_its_money_stays_in_cash(source: SyntheticProvider) -> None:
    large = run_spec(source, SPEC.model_copy(update={"initial_capital": 1e8}))
    assert any("much of the money stayed in cash" in w for w in large.warnings)


def test_a_spec_that_cannot_run_is_refused_before_the_run(source: SyntheticProvider) -> None:
    with pytest.raises(ToolError, match="NOSUCH"):
        plan_run(source, SPEC.model_copy(update={"symbols": ["NOSUCH"]}))
    with pytest.raises(ToolError, match="earlier start"):
        plan_run(source, SPEC.model_copy(update={"start": date(2025, 6, 20)}))


def test_a_run_starts_on_the_first_day_with_charge_rates_and_says_so() -> None:
    # 1 April 2023 was a Saturday. The days before it still feed the first ranking.
    prices = {name: [100.0 + i % (5 + n) for i in range(90)] for n, name in enumerate("ABCDEF")}
    old = FrameProvider(frame(prices, start="2023-01-02"))
    spec = BacktestSpec(lookback=20, start=date(2023, 1, 2))
    plan, report = plan_run(old, spec), run_spec(old, spec)
    assert plan.start == report.equity[0].date == date(2023, 4, 3)
    assert plan.sessions == len(report.equity)
    assert report.metrics.total_cost_inr and report.figures and report.figures["orders_filled"]
    said = "There are no charge rates before 2023-04-01, so trading starts on 2023-04-03."
    assert [w for w in report.warnings if "trading starts" in w.lower()] == [said]

    free = spec.model_copy(update={"costs": "zero"})
    assert plan_run(old, free).start == date(2023, 1, 30)
    assert not any("no charge rates" in w for w in run_spec(old, free).warnings)
    with pytest.raises(NoRates, match="starts on 2023-04-01"):
        plan_run(FrameProvider(frame(prices, start="2022-01-03")), spec)
