"""The trades a report lists, worked out by hand and checked against the account's own books."""

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from harness.market import ShareAction
from harness.research import BacktestTrade
from harness.risk import RiskLimits
from harness.strategy import BarView, PortfolioView, Signal
from harness.testing import FrameProvider, frame
from harness_backtest import RunResult, run_backtest
from harness_backtest.spec_run import trade_list

LOOSE = RiskLimits(
    max_position_pct=100,
    max_sector_pct=100,
    max_order_value=2_000_000,
    max_daily_loss=10_000_000,
    max_drawdown_pct=100,
)


class Scripted:
    """One decision a session: the weights to hold, or None to leave things as they are."""

    id = "scripted"

    def __init__(self, *targets: Mapping[str, float] | None) -> None:
        self._targets = list(targets)

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal] | None:
        targets = self._targets.pop(0) if self._targets else None
        return None if targets is None else [Signal(s, w) for s, w in targets.items()]


def as_written(signals: Sequence[Signal], bars: BarView) -> dict[str, float]:
    return {s.symbol: s.strength for s in signals}


def run(provider: FrameProvider, *targets: Mapping[str, float] | None, **options: Any) -> RunResult:
    # Of ₹1,00,000, a weight of 0.1 is ₹9,800 of shares: 2% is kept back.
    return run_backtest(
        provider,
        Scripted(*targets),
        sizing=as_written,
        limits=LOOSE,
        starting_cash=100_000,
        slippage_bps=0,
        **options,
    )


# A: buy 98 at 100, buy 98 more at 110, sell 107 at 120, sell the last 89 at 100.
# B: bought on the last day and still held. Nothing is decided on the third day, because shares
# bought that day can't be sold yet.
PRICES = {
    "A": [100.0, 100.0, 110.0, 110.0, 120.0, 100.0, 100.0],
    "B": [50.0] * 7,
}
DECISIONS: tuple[dict[str, float] | None, ...] = (
    {"A": 0.1},
    {"A": 0.2},
    None,
    {"A": 0.1},
    {},
    {"B": 0.1},
)


def closed_and_held(trades: list[BacktestTrade]) -> tuple[list[BacktestTrade], list[BacktestTrade]]:
    closed = [t for t in trades if t.exit_day is not None]
    assert trades[: len(closed)] == closed  # those still held come last
    return closed, trades[len(closed) :]


def test_trades_worked_out_by_hand() -> None:
    result = run(FrameProvider(frame(PRICES)), *DECISIONS, costs="zero")
    trades, profit = trade_list(result)
    closed, held = closed_and_held(trades)
    days = [d.date() for d in frame(PRICES).index]

    # 98 at 100 and 98 at 110 make 196 at 105. A sale of part of them is a trade of its own.
    assert [
        (t.quantity, t.entry_day, t.entry_price, t.exit_day, t.exit_price, t.net_profit)
        for t in closed
    ] == [
        (107, days[1], Decimal("105.00"), days[4], Decimal("120.00"), Decimal("1605.00")),
        (89, days[1], Decimal("105.00"), days[5], Decimal("100.00"), Decimal("-445.00")),
    ]
    assert profit == Decimal("1160.00") == result.account.realised_pnl
    (b,) = held
    assert (b.symbol, b.entry_day, b.entry_price) == ("B", days[6], Decimal("50.00"))
    assert (b.exit_day, b.exit_price, b.net_profit) == (None, None, None)


def test_the_charges_are_inside_the_profit_to_the_paisa() -> None:
    result = run(FrameProvider(frame(PRICES)), *DECISIONS)
    trades, profit = trade_list(result)
    closed, held = closed_and_held(trades)
    open_charges = sum(t.charges for t in held)

    assert open_charges > 0
    assert sum(t.charges for t in trades) == result.account.charges_paid
    assert profit == sum(t.net_profit for t in closed if t.net_profit is not None)
    assert profit == result.account.realised_pnl - (result.account.charges_paid - open_charges)


def test_a_split_during_a_trade_is_told_in_the_shares_of_the_exit() -> None:
    close = frame({"A": [100.0, 100.0, 100.0, 50.0, 55.0]})
    split = ShareAction(symbol="A", ex_date=close.index[3].date(), ratio=2)
    result = run(FrameProvider(close, actions=[split]), {"A": 0.1}, None, None, {}, costs="zero")

    (trade,), profit = trade_list(result)

    assert (trade.quantity, trade.entry_price, trade.exit_price) == (196, 50, 55)
    assert trade.entry_day == date(2024, 1, 2)
    assert profit == Decimal("980.00") == result.account.realised_pnl


def split_after_a_rise(ratio: float, after: float, **options: Any) -> RunResult:
    # 98 shares bought at 100. They close at 200 the day before the split, and at ``after`` from it.
    close = frame({"A": [100.0, 100.0, 200.0, after, after]})
    split = ShareAction(symbol="A", ex_date=close.index[3].date(), ratio=ratio)
    return run(FrameProvider(close, actions=[split]), {"A": 0.1}, None, None, {}, **options)


def test_the_cash_for_part_of_a_share_is_in_the_profit_and_in_no_trade() -> None:
    # 98 shares become 122 and a half. The half cost ₹40 and is paid out at ₹80.
    (trade,), profit = trade_list(split_after_a_rise(1.25, 160.0, costs="zero"))

    assert (trade.quantity, trade.entry_price, trade.net_profit) == (122, 80, Decimal("9760.00"))
    assert profit == Decimal("9800.00")


def test_a_split_that_leaves_no_whole_share_is_in_the_profit() -> None:
    # 98 shares become 0.98 of one, paid out at ₹20,000 a share. They cost ₹9,800.
    result = split_after_a_rise(0.01, 20_000.0, costs="zero")

    assert trade_list(result) == ([], Decimal("9800.00"))


@pytest.mark.parametrize(("ratio", "after"), [(1.25, 160.0), (0.01, 20_000.0)])
def test_the_profit_after_a_split_is_what_the_account_made(ratio: float, after: float) -> None:
    result = split_after_a_rise(ratio, after)
    _, profit = trade_list(result)

    assert result.account.positions == []
    assert result.account.charges_paid > 0
    assert profit == result.account.realised_pnl - result.account.charges_paid


def test_nothing_bought_is_an_empty_list() -> None:
    assert trade_list(run(FrameProvider(frame(PRICES)))) == ([], 0)
