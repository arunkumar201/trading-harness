"""A spec run through the paper account, with the shape of the quick backtest's report."""

import time
from datetime import date
from decimal import Decimal

import pytest
from harness.market import Instrument, SyntheticProvider, listings
from harness.research import BacktestReport, BacktestSpec
from harness.strategy import BarView, PortfolioView, Signal
from harness.strategy.registry import StrategyEntry, StrategyRegistry
from harness.tools import ToolError
from harness_backtest import RankedStrategy, plan_run, run_spec, spec_run
from harness_backtest.charges import BROKERAGE, broker_charges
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
    last = report.equity[-1]
    assert last.net == report.metrics.final_net_value
    assert last.gross is not None and last.net is not None
    assert last.gross - last.net == pytest.approx(report.metrics.total_cost_inr, abs=0.02)
    assert report.folds and report.figures and report.run_card
    assert BacktestReport.model_validate_json(report.model_dump_json()) == report


def test_the_report_lists_every_trade(source: SyntheticProvider, report: BacktestReport) -> None:
    assert report.trades and report.trades_left_out == 0
    closed = [t for t in report.trades if t.exit_day is not None]
    held = report.trades[len(closed) :]
    assert held and all(t.exit_day is None and t.net_profit is None for t in held)
    assert report.figures and report.figures["metrics"]["trade_count"] == len(closed) > 0
    assert [t.exit_day for t in closed] == sorted(t.exit_day for t in closed if t.exit_day)
    for trade in closed:
        assert trade.exit_day and trade.exit_price and trade.net_profit is not None
        assert trade.entry_day < trade.exit_day
        made = (trade.exit_price - trade.entry_price) * trade.quantity - trade.charges
        # Prices are rounded to paise, so a large holding is off by its share count of half paise.
        assert trade.net_profit == pytest.approx(made, abs=0.01 * trade.quantity + 0.02)
    # Every rupee of the charges is in one of them.
    booked = report.figures["charges_inr"]
    assert sum(t.charges for t in report.trades) == pytest.approx(
        booked, abs=0.01 * len(report.trades)
    )
    first = closed[0]
    close = source.raw_closes([first.symbol], start=first.exit_day, end=first.exit_day)
    assert first.exit_price == pytest.approx(float(close.iloc[0, 0]), rel=0.001)


def test_a_long_list_of_trades_keeps_the_newest(
    source: SyntheticProvider, report: BacktestReport, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(spec_run, "MOST_TRADES", 3)
    short = run_spec(source, SPEC)
    assert report.trades and short.trades == report.trades[-3:]
    assert short.trades_left_out == len(report.trades) - 3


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
    old = broker_charges(date(2020, 1, 1), "BUY", Decimal(100_000), "full_service")
    assert old.brokerage == 500


class Peeks(RankedStrategy):
    """Ranks by the last price of the whole history instead of today's."""

    def __init__(self, spec: BacktestSpec, prices: SyntheticProvider) -> None:
        super().__init__(spec)
        close = prices.panel([i.symbol for i in prices.instruments()])["close"]
        self._best = str((close.iloc[-1] / close.iloc[0]).idxmax())

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal] | None:
        return None if super().on_bar(bars, portfolio) is None else [Signal(self._best)]


def test_the_report_says_whether_the_strategy_used_later_prices(
    source: SyntheticProvider, report: BacktestReport
) -> None:
    assert report.figures and report.figures["lookahead"] == []
    assert not any("Nobody checked" in w or "reads the future" in w for w in report.warnings)
    peeking = StrategyRegistry([StrategyEntry("momentum", 1, lambda spec: Peeks(spec, source))])
    caught = run_spec(source, SPEC, strategies=peeking)
    assert caught.figures and caught.figures["lookahead"]
    assert "reads the future" in caught.warnings[0]
    # The check put the real prices back.
    assert run_spec(source, SPEC).equity == report.equity


def test_a_check_that_would_take_too_long_is_left_out(
    source: SyntheticProvider, report: BacktestReport
) -> None:
    late = run_spec(source, SPEC, check_until=time.monotonic())
    assert late.figures and late.figures["lookahead"] is None
    assert "Nobody checked" in late.warnings[0]
    assert late.equity == report.equity


class NoRoom(RankedStrategy):
    """Runs once. Every later one finds no memory."""

    made = 0

    def __init__(self, spec: BacktestSpec) -> None:
        super().__init__(spec)
        NoRoom.made += 1
        if NoRoom.made > 1:
            raise MemoryError


class NeverDecides(RankedStrategy):
    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> None:
        return None


@pytest.mark.parametrize("strategy", [NoRoom, NeverDecides])
def test_a_check_that_cannot_be_done_does_not_blame_the_strategy(
    source: SyntheticProvider, strategy: type[RankedStrategy]
) -> None:
    done = run_spec(
        source, SPEC, strategies=StrategyRegistry([StrategyEntry("momentum", 1, strategy)])
    )
    assert done.figures and done.figures["lookahead"] is None
    assert "Nobody checked" in done.warnings[0]


def test_it_shows_that_it_is_alive_during_the_check(source: SyntheticProvider) -> None:
    seen: list[tuple[int, int]] = []
    run_spec(source, SPEC, on_session=lambda *at: seen.append(at))
    total = plan_run(source, SPEC).sessions
    assert seen[:total] == [(n, total) for n in range(1, total + 1)]
    assert len(seen) > total and set(seen[total:]) == {(total, total)}


def test_a_bse_listing_passes_the_check() -> None:
    source = SyntheticProvider(seed=11, end=date(2025, 6, 30), years=1)
    symbols = [i.symbol for i in listings(source) if i.exchange == "BSE"][:3]
    assert len(symbols) == 3
    done = run_spec(source, SPEC.model_copy(update={"symbols": symbols, "top_n": 1}))
    assert done.figures and done.figures["lookahead"] == []


class NoLongerListed(SyntheticProvider):
    """As with real prices: a stock that stopped trading keeps its bars and leaves the list."""

    def instruments(self) -> list[Instrument]:
        return [i for i in super().instruments() if i.symbol != "ZELQORA"]


def test_a_stock_that_stopped_trading_is_no_reason_to_blame_the_strategy() -> None:
    source = NoLongerListed(seed=11, end=date(2025, 6, 30), years=1)
    spec = SPEC.model_copy(update={"symbols": ["ZELQORA", "NIMBRASK"], "top_n": 1})
    done = run_spec(source, spec)
    assert done.figures and done.figures["lookahead"] == []


def test_prices_that_change_during_the_check_do_not_blame_the_strategy() -> None:
    source = SyntheticProvider(seed=11, end=date(2025, 7, 3), years=2)

    def new_session(done: int, total: int) -> None:
        if done == total:
            source._end = date(2025, 7, 4)  # which also drops the oldest one

    done = run_spec(source, SPEC, on_session=new_session)
    assert done.figures and done.figures["lookahead"] is None
    assert "Nobody checked" in done.warnings[0]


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
