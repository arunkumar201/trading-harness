import json
from collections.abc import Mapping
from datetime import date
from decimal import Decimal

import pandas as pd
from harness.market import MarketDataProvider, SyntheticProvider
from harness.paper import OrderTicket, PaperAccount, RiskLimits
from harness.research import BacktestSpec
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
    rebalance,
    run_backtest,
    submit,
)
from harness_backtest.replay import sessions

START = date(2024, 7, 1)
SPEC = BacktestSpec(strategy="momentum", lookback=60, top_n=5, rebalance_days=21)


class Peeking:
    """Buys what will have risen most tomorrow, using the full data source it was handed."""

    def __init__(self, source: MarketDataProvider) -> None:
        symbols = [i.symbol for i in source.instruments()]
        self._next = source.panel(symbols)["close"].pct_change().shift(-1)

    def decide(self, market: MarketDataProvider) -> Mapping[str, float]:
        best = self._next.loc[pd.Timestamp(market.last_session())].nlargest(3)
        return {str(s): 1 / 3 for s in best.index}


def _orders(sent) -> list[tuple]:
    return [
        (s.day, s.ticket.symbol, s.ticket.side, s.ticket.quantity, s.order and s.order.status)
        for s in sent
    ]


def test_orders_go_out_the_session_after_the_decision(source: SyntheticProvider) -> None:
    result = run_backtest(source, RankedStrategy(SPEC), start=START)
    days = sessions(source, START, None)
    after = {days[days.index(d) + 1] for d in result.decisions if d != days[-1]}
    assert result.sent
    assert {s.day for s in result.sent} <= after
    assert any(s.order and s.order.status == "COMPLETE" for s in result.sent)


def test_the_same_days_in_paper_give_the_same_orders(source: SyntheticProvider) -> None:
    back = run_backtest(source, RankedStrategy(SPEC), start=START)

    days = sessions(source, START, None)
    market = ReplayProvider(source, days[0])
    account = DatedPaperAccount(market, account_id="paper", clock=SessionClock(market))
    paper = TradingRun(account, market, RankedStrategy(SPEC))
    sent = []
    for day in days:
        market.advance_to(day)
        sent += paper.step()[0]
        assert paper.step() == ([], None)  # a second run on the same day does nothing

    assert _orders(sent) == _orders(back.sent)
    assert paper.account.snapshot().cash == back.account.cash


def test_a_strategy_that_reads_tomorrow_is_caught(source: SyntheticProvider) -> None:
    assert check_lookahead(source, Peeking, start=START, checks=3)


def test_an_honest_strategy_passes_the_lookahead_check(source: SyntheticProvider) -> None:
    assert check_lookahead(source, lambda _: RankedStrategy(SPEC), start=START, checks=3) == []


def test_report_is_json_and_says_what_it_cannot_know(source: SyntheticProvider) -> None:
    report = build_report(run_backtest(source, RankedStrategy(SPEC), start=START))
    json.dumps(report, allow_nan=False)
    assert report["orders_filled"] > 0
    assert report["charges_inr"] > 0
    assert report["metrics"]["trade_count"] >= 0
    assert len(report["equity"]) == report["sessions"]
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


def test_a_stock_at_its_circuit_limit_is_held_back() -> None:
    provider = FrameProvider(frame({"A": [100.0, 100.0, 110.0]}))
    account = PaperAccount(provider, clock=SessionClock(provider))
    bands = PriceBands([BandRow("A", date(2020, 1, 1), Decimal("0.10"))])
    ticket = OrderTicket(symbol="A", side="BUY", quantity=1)
    (sent,) = submit(account, provider, [ticket], bands)
    assert sent.order is None
    assert sent.reason == "Locked at the circuit limit."
    assert not account.snapshot().orders


def test_a_sale_over_the_order_limit_goes_in_parts() -> None:
    provider = FrameProvider(frame({"A": [100.0, 300.0]}), visible=1)
    account = PaperAccount(provider, clock=SessionClock(provider))
    account.place_order(OrderTicket(symbol="A", side="BUY", quantity=1500))
    provider.advance()

    tickets = rebalance(account.snapshot(), {}, {"A": 300.0})

    assert [t.side for t in tickets] == ["SELL", "SELL", "SELL"]
    assert sum(t.quantity for t in tickets) == 1500
    sent = submit(account, provider, tickets, PriceBands(default=None))
    assert all(s.order and s.order.status == "COMPLETE" for s in sent)
    assert not account.snapshot().positions


class Scripted:
    """Decides what the test wrote for each call."""

    def __init__(self, *targets: Mapping[str, float] | None) -> None:
        self._targets = list(targets)

    def decide(self, market: MarketDataProvider) -> Mapping[str, float] | None:
        return self._targets.pop(0) if self._targets else None


def test_a_sale_of_a_stock_that_stopped_trading_is_recorded_and_reported() -> None:
    gone = float("nan")
    provider = FrameProvider(
        frame({"A": [100.0, 100.0, 100.0, gone, gone], "B": [50.0, 50.0, 50.0, 50.0, 50.0]})
    )

    result = run_backtest(provider, Scripted({"A": 0.1}, None, {}))

    (sell,) = [s for s in result.sent if s.ticket.side == "SELL"]
    assert sell.order is None
    assert sell.reason == "The stock did not trade."
    report = build_report(result)
    assert report["orders_refused"] == {"The stock did not trade.": 1}
    assert any("A did not trade" in w for w in report["warnings"])


class PeekingAtVolume:
    """Buys what will be traded most tomorrow."""

    def __init__(self, source: MarketDataProvider) -> None:
        symbols = [i.symbol for i in source.instruments()]
        self._next = source.panel(symbols)["volume"].shift(-1)

    def decide(self, market: MarketDataProvider) -> Mapping[str, float]:
        best = self._next.loc[pd.Timestamp(market.last_session())].nlargest(3)
        return {str(s): 1 / 3 for s in best.index}


def test_a_strategy_that_reads_tomorrows_volume_is_caught(source: SyntheticProvider) -> None:
    assert check_lookahead(source, PeekingAtVolume, start=START, checks=3)
