import json
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pandas as pd
import pytest
from harness.construction import TargetPortfolio, diff
from harness.market import MarketDataProvider, ShareAction, SyntheticProvider
from harness.paper import OrderTicket, PaperAccount, RiskLimits
from harness.research import BacktestSpec
from harness.strategy import BarView, LaterBar, PortfolioView, Signal, Strategy
from harness.testing import FrameProvider, SessionClock, frame
from harness_backtest import (
    BandRow,
    DatedPaperAccount,
    PriceBands,
    RankedStrategy,
    ReplayProvider,
    TradingRun,
    build_report,
    check_lookahead,
    run_backtest,
    submit,
)
from harness_backtest.replay import sessions
from harness_backtest.report import trades

START = date(2024, 7, 1)
SPEC = BacktestSpec(strategy="momentum", lookback=60, top_n=5, rebalance_days=21)


class Peeking:
    """Buys what will have risen most tomorrow, using the full data source it was handed."""

    id = "peeking"

    def __init__(self, source: MarketDataProvider) -> None:
        symbols = [i.symbol for i in source.instruments()]
        self._next = source.panel(symbols)["close"].pct_change().shift(-1)

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal]:
        best = self._next.loc[pd.Timestamp(bars.session)].nlargest(3)
        return [Signal(str(s)) for s in best.index]


def _orders(sent) -> list[tuple]:
    return [
        (s.day, s.ticket.symbol, s.ticket.side, s.ticket.quantity, s.order and s.order.status)
        for s in sent
    ]


def test_nothing_fills_on_the_day_it_was_decided() -> None:
    provider = FrameProvider(
        frame({"A": [100.0, 101.0, 102.0, 103.0, 104.0], "B": [50.0, 51.0, 52.0, 53.0, 54.0]})
    )
    days = sessions(provider, None, None)

    result = run_backtest(
        provider, Scripted({"A": 0.1}, None, {"B": 0.1}), sizing=as_written, slippage_bps=0
    )

    assert [(s.day, s.ticket.symbol, s.ticket.side) for s in result.sent] == [
        (days[0], "A", "BUY"),
        (days[2], "A", "SELL"),
        (days[2], "B", "BUY"),  # there is cash for it without the sale
    ]
    assert [(f.day, f.symbol, f.price) for f in result.fills] == [
        (days[1], "A", 101.0),
        (days[3], "A", 103.0),
        (days[3], "B", 53.0),
    ]


def test_the_same_days_in_paper_give_the_same_orders(source: SyntheticProvider) -> None:
    back = run_backtest(source, RankedStrategy(SPEC), start=START)

    days = sessions(source, START, None)
    market = ReplayProvider(source, days[0])
    limits = RiskLimits(max_auto_fills_per_strategy=10_000)  # as if a person kept resuming it
    account = DatedPaperAccount(
        market, limits=limits, account_id="paper", clock=SessionClock(market)
    )
    paper = TradingRun(account, market, RankedStrategy(SPEC), pause=lambda _: None)
    sent = []
    for day in days:
        market.advance_to(day)
        sent += paper.step()[0]
        assert paper.step() == ([], None)  # a second run on the same day does nothing

    assert _orders(sent) == _orders(back.sent)
    assert paper.account.snapshot().cash == back.account.cash


def _held(run, day) -> set[str]:
    return set(run.decisions[day])


def test_a_strategy_that_reads_tomorrow_is_caught(source: SyntheticProvider) -> None:
    real = run_backtest(source, Peeking(source), start=START)
    found = check_lookahead(source, Peeking, start=START, checks=3)

    assert found
    for f in found:
        # Tomorrow is the first day that changed, so today is the first decision that can.
        assert f.day == f.scrambled_after
        assert f.symbols and set(f.symbols) & _held(real, f.day)


def test_an_honest_strategy_passes_the_lookahead_check(source: SyntheticProvider) -> None:
    assert check_lookahead(source, lambda _: RankedStrategy(SPEC), start=START, checks=3) == []


def test_report_is_json_and_says_what_it_cannot_know(source: SyntheticProvider) -> None:
    report = build_report(run_backtest(source, RankedStrategy(SPEC), start=START))
    json.dumps(report, allow_nan=False)
    assert report["orders_filled"] > 0
    assert report["charges_inr"] > 0
    assert report["metrics"]["trade_count"] >= 0
    # A loss limit stops this run. The curve goes on after it.
    assert len(report["equity"]) == report["whole_period"]["sessions"] > report["sessions"]
    text = " ".join(report["warnings"])
    assert "made up" in text
    assert "delisted" in text
    assert "price band" in text


def test_a_tripped_risk_limit_is_reported(source: SyntheticProvider) -> None:
    result = run_backtest(
        source, RankedStrategy(SPEC), start=START, limits=RiskLimits(max_daily_loss=100)
    )
    assert result.stopped_on is not None
    assert any("stopped trading" in w for w in build_report(result)["warnings"])
    assert not [s for s in result.sent if s.day > result.stopped_on and s.reason is None]


def test_a_stock_at_its_circuit_limit_does_not_fill() -> None:
    provider = FrameProvider(frame({"A": [100.0, 110.0]}), visible=1)
    bands = PriceBands([BandRow("A", date(2020, 1, 1), Decimal("0.10"))])
    account = DatedPaperAccount(provider, bands=bands, clock=SessionClock(provider))
    account.place_order(OrderTicket(symbol="A", side="BUY", quantity=1))
    provider.advance()

    snapshot = account.snapshot()

    assert [o.status for o in snapshot.orders] == ["OPEN"]
    assert not snapshot.positions


def test_the_report_counts_the_fills_a_circuit_limit_held_back() -> None:
    provider = FrameProvider(frame({"A": [100.0, 110.0, 121.0, 121.0, 121.0]}))
    bands = PriceBands([BandRow("A", date(2020, 1, 1), Decimal("0.10"))])
    result = run_backtest(provider, Scripted({"A": 0.1}), bands=bands, sizing=as_written)
    assert build_report(result)["fills_blocked"] == {"UPPER_BAND": 2}
    assert [f.price for f in result.fills] == [121.1]


def test_a_sale_over_the_order_limit_goes_in_parts() -> None:
    provider = FrameProvider(frame({"A": [100.0, 100.0, 300.0, 300.0]}), visible=1)
    account = PaperAccount(provider, clock=SessionClock(provider))
    account.place_order(OrderTicket(symbol="A", side="BUY", quantity=1500))
    provider.advance(2)

    tickets = diff(TargetPortfolio({}), account.snapshot(), {"A": 300.0})

    assert [t.side for t in tickets] == ["SELL", "SELL", "SELL"]
    assert sum(t.quantity for t in tickets) == 1500
    submit(account, provider, tickets)
    assert diff(TargetPortfolio({}), account.snapshot(), {"A": 300.0}) == []  # already on their way
    provider.advance()
    assert not account.snapshot().positions


class Scripted:
    """Wants what the test wrote for each call. Size it with :func:`as_written`."""

    id = "scripted"

    def __init__(self, *targets: Mapping[str, float] | None) -> None:
        self._targets = list(targets)

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal] | None:
        targets = self._targets.pop(0) if self._targets else None
        return None if targets is None else [Signal(s, w) for s, w in targets.items()]


def as_written(signals: Sequence[Signal], bars: BarView) -> dict[str, float]:
    return {s.symbol: s.strength for s in signals}


def test_a_sale_of_a_stock_that_stopped_trading_is_recorded_and_reported() -> None:
    gone = float("nan")
    provider = FrameProvider(
        frame({"A": [100.0, 100.0, 100.0, gone, gone], "B": [50.0, 50.0, 50.0, 50.0, 50.0]})
    )

    result = run_backtest(provider, Scripted({"A": 0.1}, None, None, {}), sizing=as_written)

    (sell,) = [s for s in result.sent if s.ticket.side == "SELL"]
    assert sell.order.reason_code == "NOT_TRADABLE"
    report = build_report(result)
    assert report["orders_refused"] == {sell.reason: 1}
    assert any("A did not trade" in w for w in report["warnings"])


class PeekingAtVolume:
    """Buys what will be traded most tomorrow."""

    id = "peeking"

    def __init__(self, source: MarketDataProvider) -> None:
        symbols = [i.symbol for i in source.instruments()]
        self._next = source.panel(symbols)["volume"].shift(-1)

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal]:
        best = self._next.loc[pd.Timestamp(bars.session)].nlargest(3)
        return [Signal(str(s)) for s in best.index]


def test_a_strategy_that_reads_tomorrows_volume_is_caught(source: SyntheticProvider) -> None:
    found = check_lookahead(source, PeekingAtVolume, start=START, checks=3)

    assert found
    assert all(f.symbols and f.day == f.scrambled_after for f in found)


# --- paper mode trades like the backtest ---------------------------------------------------------

LOOSE = RiskLimits(
    max_position_pct=100,
    max_sector_pct=100,
    max_order_value=2_000_000,
    max_daily_loss=10_000_000,
    max_drawdown_pct=100,
)


def _paper(
    provider: MarketDataProvider, strategy: Strategy, days: list[date], **limits: object
) -> tuple[ReplayProvider, TradingRun]:
    market = ReplayProvider(provider, days[0])
    account = DatedPaperAccount(
        market,
        limits=LOOSE.model_copy(update=limits),
        account_id="paper",
        clock=SessionClock(market),
    )
    return market, TradingRun(account, market, strategy, pause=lambda _: None)


def test_a_restarted_paper_job_sends_the_same_orders(source: SyntheticProvider) -> None:
    days = sessions(source, START, None)[:70]
    market, steady = _paper(source, RankedStrategy(SPEC), days, max_auto_fills_per_strategy=10_000)
    other, job = _paper(source, RankedStrategy(SPEC), days, max_auto_fills_per_strategy=10_000)
    expected, got = [], []
    for day in days:
        market.advance_to(day)
        other.advance_to(day)
        expected += steady.step()[0]
        got += job.step()[0]
        saved = json.loads(json.dumps([job.account.to_state(), job.to_state()]))
        account = DatedPaperAccount.from_state(saved[0], other, clock=SessionClock(other))
        job = TradingRun(account, other, RankedStrategy(SPEC), pause=lambda _: None)
        job.restore(saved[1])

    assert _orders(got) == _orders(expected)


def test_strategy_orders_are_marked_and_kept_under_the_rate_limit() -> None:
    names = [f"S{i}" for i in range(8)]
    provider = FrameProvider(frame({n: [100.0, 100.0] for n in names}), visible=1)
    now = [datetime(2024, 1, 1, 11, tzinfo=UTC)]

    def pause(seconds: float) -> None:
        now[0] += timedelta(seconds=seconds)

    account = PaperAccount(provider, clock=lambda: now[0])
    run = TradingRun(
        account, provider, Scripted({n: 0.05 for n in names}), sizing=as_written, pause=pause
    )

    sent, _ = run.step()

    assert [s.reason for s in sent] == [None] * 8
    assert {s.order.strategy_id for s in sent} == {"scripted"}


def test_a_strategy_that_decides_daily_still_buys() -> None:
    rising = [100.0 * 1.1**i for i in range(6)]
    provider = FrameProvider(frame({"A": rising, "B": [50.0] * 6}))
    daily = Scripted({"A": 0.3}, None, *[{"A": 0.3, "B": 0.3}] * 4)  # trims A every day

    result = run_backtest(provider, daily, sizing=as_written, limits=LOOSE)

    assert "B" in {f.symbol for f in result.fills}


def test_buys_wait_for_a_late_sale() -> None:
    # A closes at its lower limit twice, so its sale fills two days late.
    provider = FrameProvider(
        frame({"A": [100.0, 100.0, 100.0, 80.0, 64.0, 66.0, 66.0], "B": [50.0] * 7})
    )
    days = sessions(provider, None, None)

    result = run_backtest(
        provider,
        Scripted({"A": 0.9}, None, {"B": 0.9}),
        sizing=as_written,
        limits=LOOSE,
        slippage_bps=0,
    )

    assert [(f.day, f.symbol, f.side) for f in result.fills] == [
        (days[1], "A", "BUY"),
        (days[5], "A", "SELL"),
        (days[6], "B", "BUY"),
    ]


def test_a_new_decision_replaces_a_waiting_buy() -> None:
    # B closes at its upper limit twice, so the buy is still waiting when the strategy drops it.
    provider = FrameProvider(frame({"B": [100.0, 120.0, 144.0, 145.0, 145.0]}))

    result = run_backtest(provider, Scripted({"B": 0.1}, None, {}), sizing=as_written, limits=LOOSE)

    assert result.fills == []
    assert result.cancelled == ["Replaced by a newer decision."]


def test_a_split_does_not_spoil_the_trades() -> None:
    close = frame({"A": [100.0, 100.0, 100.0, 55.0, 55.0, 55.0]})
    split = ShareAction(symbol="A", ex_date=close.index[3].date(), ratio=2)
    provider = FrameProvider(close, actions=[split])

    result = run_backtest(
        provider,
        Scripted({"A": 0.1}, None, None, {}),
        sizing=as_written,
        limits=LOOSE,
        slippage_bps=0,
    )
    (trade,) = trades(result)

    bought, sold = result.fills
    assert trade.size == sold.quantity == 2 * bought.quantity
    assert trade.entry_price == 50.0
    assert trade.pnl > 0


def test_a_band_listed_late_still_counts_as_assumed() -> None:
    provider = FrameProvider(frame({"A": [100.0, 101.0, 102.0]}))
    last = sessions(provider, None, None)[-1]
    bands = PriceBands([BandRow("A", last, Decimal("0.10"))])

    result = run_backtest(provider, Scripted({"A": 0.1}), sizing=as_written, bands=bands)

    assert any("no price band listed" in w for w in build_report(result)["warnings"])


def test_a_peek_through_the_original_source_is_caught(source: SyntheticProvider) -> None:
    ignores_its_argument = lambda _: Peeking(source)  # noqa: E731

    assert check_lookahead(source, ignores_its_argument, start=START, checks=3)
    assert "panel" not in vars(source)  # the source is put back as it was


# --- the path from signals to orders --------------------------------------------------------------


def test_a_strategy_that_asks_for_tomorrow_stops_the_run(source: SyntheticProvider) -> None:
    class AsksForTomorrow:
        id = "asks"

        def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal]:
            bars.panel(["ZELQORA"], end=bars.session + timedelta(days=1))
            return []

    with pytest.raises(LaterBar):
        run_backtest(source, AsksForTomorrow(), start=START)


def test_a_run_stays_inside_the_gross_limit(source: SyntheticProvider) -> None:
    limits = LOOSE.model_copy(update={"max_gross_exposure_pct": 40.0})

    result = run_backtest(source, RankedStrategy(SPEC), start=START, limits=limits)

    assert result.decisions
    assert all(sum(d.values()) <= 0.4 + 1e-12 for d in result.decisions.values())
    assert not [s for s in result.sent if s.order.reason_code == "MAX_GROSS"]


def test_a_strategy_sees_what_the_account_holds() -> None:
    provider = FrameProvider(frame({"A": [100.0, 100.0, 100.0]}))
    seen: list[PortfolioView] = []

    class Watches:
        id = "watches"

        def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal]:
            seen.append(portfolio)
            return [Signal("A")]

    run_backtest(provider, Watches(), limits=LOOSE, slippage_bps=0)

    assert [dict(p.quantities) for p in seen[:2]] == [{}, {"A": 9800}]
    assert seen[0].cash == seen[0].equity == 1_000_000
    assert seen[1].cash < 20_000 < seen[1].equity
