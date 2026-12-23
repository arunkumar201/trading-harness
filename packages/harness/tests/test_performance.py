"""Performance of the paper account. Every expected figure was worked out by hand."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from harness.market import SyntheticProvider
from harness.orders import OrderTicket
from harness.paper import PaperAccount
from harness.performance import PaperPerformance, paper_performance
from harness.testing import FrameProvider, SessionClock, frame

FIRST, SECOND, THIRD, FOURTH = (date(2024, 1, day) for day in (1, 2, 3, 4))


def account(closes: dict[str, list[float]], **options: Any) -> PaperAccount:
    provider = FrameProvider(frame(closes), visible=1)
    return PaperAccount(
        provider,
        starting_cash=100_000,
        slippage_bps=0,
        clock=SessionClock(provider),
        **options,
    )


def started(acc: PaperAccount) -> list[dict[str, Any]]:
    return [e.payload for e in acc.pending_events if e.type == "SessionStarted"]


def measure(acc: PaperAccount) -> PaperPerformance:
    shown = acc.snapshot()
    return paper_performance(acc.provider, started(acc), as_of=shown.as_of, equity=shown.equity)


def curve(equity: Sequence[str]) -> PaperPerformance:
    """An account with these closing equities and one stock that never moves."""
    provider = FrameProvider(frame({"A": [100.0] * len(equity)}))
    days = [day.date() for day in provider.close.index]
    events = [
        {"session": str(day), "previous_session": str(before), "day_start_equity": value}
        for before, day, value in zip(days, days[1:], equity, strict=False)
    ]
    return paper_performance(provider, events, as_of=days[-1], equity=Decimal(equity[-1]))


def test_the_curve_and_the_benchmark() -> None:
    acc = account({"A": [100, 110, 99, 121], "B": [50, 50, 50, 50]}, costs="zero")
    acc.place_order(OrderTicket(symbol="A", side="BUY", quantity=100))
    for _ in range(3):
        acc.provider.advance()
        acc.refresh()
    found = measure(acc)
    # Bought 100 at 110: then 100 * 99 is 1,100 less, and 100 * 121 is 1,100 more than was paid.
    assert [(p.date, p.equity) for p in found.points] == [
        (FIRST, Decimal("100000.00")),
        (SECOND, Decimal("100000.00")),
        (THIRD, Decimal("98900.00")),
        (FOURTH, Decimal("101100.00")),
    ]
    assert (found.since, found.as_of, found.sessions) == (FIRST, FOURTH, 4)
    assert found.total_return.value == pytest.approx(0.011)
    assert found.max_drawdown.value == pytest.approx(-0.011)
    # A moves +10%, -10% and +22.2222%, and B stays, so the pair moves half as much:
    # 1.05 * 0.95 * 1.111111 = 1.108333.
    assert [p.benchmark for p in found.points] == [100.0, 105.0, 99.75, 110.8333]
    assert found.benchmark.total_return.value == pytest.approx(0.108333, abs=1e-6)
    assert found.excess_return.value == pytest.approx(-0.097333, abs=1e-6)
    assert "equal weight" in found.benchmark.name.lower()


def test_charges_count_from_the_session_they_were_paid_in() -> None:
    acc = account({"A": [100, 100, 100]})
    acc.place_order(OrderTicket(symbol="A", side="BUY", quantity=100))
    for _ in range(2):
        acc.provider.advance()
        acc.refresh()
    paid = acc.snapshot().charges_paid
    assert paid > 0
    left = 100_000 - paid
    assert [p.equity for p in measure(acc).points] == [Decimal("100000.00"), left, left]


def test_later_prices_never_change_an_earlier_point() -> None:
    acc = account({"A": [100, 110, 99, 121], "B": [50, 55, 60, 10]}, costs="zero")
    acc.place_order(OrderTicket(symbol="A", side="BUY", quantity=100))
    before: list[Any] = []
    for _ in range(3):
        acc.provider.advance()
        points = measure(acc).points
        assert points[: len(before)] == before
        before = points


def test_an_account_with_no_trades() -> None:
    found = measure(account({"A": [100, 110]}))
    assert [(p.date, p.equity) for p in found.points] == [(FIRST, Decimal("100000.00"))]
    for metric in (
        found.total_return,
        found.max_drawdown,
        found.volatility,
        found.sharpe,
        found.excess_return,
        found.benchmark.total_return,
    ):
        assert metric.value is None
        assert metric.reason and "session" in metric.reason


def test_sessions_nobody_looked_at_are_flat() -> None:
    """With nothing held the account jumps to the newest session, and only cash was there."""
    acc = account({"A": [100, 110, 121, 121]})
    acc.provider.advance(3)
    found = measure(acc)
    assert [p.date for p in found.points] == [FIRST, SECOND, THIRD, FOURTH]
    assert {p.equity for p in found.points} == {Decimal("100000.00")}
    assert (found.total_return.value, found.max_drawdown.value) == (0.0, 0.0)
    assert found.benchmark.total_return.value == pytest.approx(0.21)


def test_events_saved_before_they_named_the_previous_session() -> None:
    acc = account({"A": [100, 110, 99]}, costs="zero")
    acc.place_order(OrderTicket(symbol="A", side="BUY", quantity=100))
    acc.provider.advance(2)
    shown = acc.snapshot()
    old = [{k: v for k, v in e.items() if k != "previous_session"} for e in started(acc)]
    found = paper_performance(acc.provider, old, as_of=shown.as_of, equity=shown.equity)
    assert found == measure(acc)


def test_risk_figures_need_twenty_returns() -> None:
    # Up 3% then down 1%, over and over: the mean is 1% and each return is 2% away from it.
    equity = ["100000.00"]
    for i in range(20):
        step = Decimal("1.03") if i % 2 == 0 else Decimal("0.99")
        equity.append(str((Decimal(equity[-1]) * step).quantize(Decimal("0.01"))))
    short = curve(equity[:-1])
    assert short.volatility.value is None and short.sharpe.value is None
    assert short.volatility.reason == "Needs 21 sessions, and there are 20."
    assert short.total_return.value is not None
    # The sample deviation is sqrt(20 * 0.02^2 / 19) = 0.0205196, times sqrt(252) = 0.325738.
    # Sharpe is 0.01 / 0.0205196 * sqrt(252) = 7.7363.
    full = curve(equity)
    assert full.volatility.value == pytest.approx(0.325738, abs=1e-5)
    assert full.sharpe.value == pytest.approx(7.7363, abs=1e-3)
    assert full.max_drawdown.value == pytest.approx(-0.01, abs=1e-6)


def test_no_sharpe_for_equity_that_never_moved() -> None:
    found = curve(["100000.00"] * 21)
    assert found.volatility.value == 0.0
    assert found.sharpe.value is None
    assert found.sharpe.reason == "The equity didn't move, so there is no risk to divide by."


def test_sample_prices_are_marked(demo: SyntheticProvider) -> None:
    assert measure(PaperAccount(demo, clock=SessionClock(demo))).synthetic
