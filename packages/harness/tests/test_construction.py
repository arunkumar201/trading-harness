import math
from collections.abc import Mapping
from decimal import Decimal

import numpy as np
import pytest
from harness.construction import TargetPortfolio, VolatilityTarget, build_targets, diff
from harness.money import exact
from harness.orders import OrderTicket
from harness.paper import PaperAccount, RiskLimits
from harness.strategy import BarView, Signal
from harness.testing import FrameProvider, SessionClock, frame
from hypothesis import given
from hypothesis import strategies as st

LOOSE = RiskLimits(
    max_position_pct=100, max_sector_pct=100, max_order_value=2_000_000, max_open_positions=50
)
FLAT = BarView(FrameProvider(frame({"A": [100.0] * 3, "B": [100.0] * 3})))


def _orders(tickets: list[OrderTicket]) -> list[tuple[str, str, int]]:
    return [(t.symbol, t.side, t.quantity) for t in tickets]


def _account(prices: Mapping[str, list[float]], **bought: int) -> PaperAccount:
    """An account of 10 lakh rupees that bought these shares two sessions ago."""
    provider = FrameProvider(frame(prices), visible=1)
    account = PaperAccount(provider, limits=LOOSE, clock=SessionClock(provider), slippage_bps=0)
    for symbol, quantity in bought.items():
        placed = account.place_order(OrderTicket(symbol=symbol, side="BUY", quantity=quantity))
        assert placed.reason is None
    for _ in range(2):  # they can be sold a session after they were bought
        provider.advance()
        account.refresh()
    return account


# --- targets --------------------------------------------------------------------------------------


@given(
    weights=st.lists(st.floats(0, 1e6), min_size=1, max_size=30),
    limit=st.floats(0.01, 100),
)
def test_targets_never_add_up_to_more_than_the_gross_limit(
    weights: list[float], limit: float
) -> None:
    signals = [Signal(f"S{i}", w) for i, w in enumerate(weights)]
    limits = RiskLimits(max_gross_exposure_pct=limit)

    targets = build_targets(
        signals, limits, bars=FLAT, sizing=lambda s, _: {x.symbol: x.strength for x in s}
    )

    assert targets.gross <= Decimal(repr(limit)) / 100


def test_equal_weight_splits_what_the_gross_limit_allows() -> None:
    limits = RiskLimits(max_gross_exposure_pct=50)

    targets = build_targets([Signal("A"), Signal("B")], limits, bars=FLAT)

    assert targets.weights == {"A": Decimal("0.25"), "B": Decimal("0.25")}


def test_targets_under_the_limit_are_not_scaled_up() -> None:
    targets = build_targets([Signal("A")], LOOSE, bars=FLAT, sizing=lambda *_: {"A": 0.1})

    assert targets.weights == {"A": Decimal("0.1")}


def test_no_signals_means_hold_nothing() -> None:
    assert build_targets([], LOOSE, bars=FLAT).weights == {}
    assert build_targets([], LOOSE, bars=FLAT, sizing=VolatilityTarget()).weights == {}


@pytest.mark.parametrize("sized", [{"A": -0.1}, {"A": math.nan}, {"A": math.inf}, {"B": 0.1}])
def test_a_sizing_rule_that_makes_no_sense_is_refused(sized: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        build_targets([Signal("A")], LOOSE, bars=FLAT, sizing=lambda *_: sized)


def test_two_signals_for_one_stock_are_refused() -> None:
    with pytest.raises(ValueError):
        build_targets([Signal("A"), Signal("A")], LOOSE, bars=FLAT)


def test_a_volatility_target_gives_each_stock_the_same_risk() -> None:
    swing = np.array([1.0, -1.0] * 40)
    calm, jumpy = (100 * np.cumprod(1 + size * swing) for size in (0.01, 0.03))
    new = [math.nan] * 75 + [100.0, 101.0, 100.0, 101.0, 100.0]
    prices = frame({"CALM": calm, "JUMPY": jumpy, "FLAT": [100.0] * 80, "NEW": new})
    signals = [Signal(s) for s in prices.columns]

    targets = build_targets(
        signals,
        LOOSE,
        bars=BarView(FrameProvider(prices)),
        sizing=VolatilityTarget(annual=0.10, lookback=60),
    )

    # FLAT and NEW have no volatility to measure, so they get nothing.
    assert set(targets.weights) == {"CALM", "JUMPY"}
    risk = 0.01 * math.sqrt(60 / 59) * math.sqrt(252)
    assert float(targets.weights["CALM"]) == pytest.approx(0.10 / 4 / risk, rel=1e-6)
    assert float(targets.weights["JUMPY"]) == pytest.approx(0.10 / 4 / risk / 3, rel=1e-6)


@pytest.mark.parametrize("bad", [{"annual": 0}, {"annual": math.nan}, {"lookback": 1}])
def test_a_volatility_target_needs_sensible_numbers(bad: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        VolatilityTarget(**bad)


# --- orders ---------------------------------------------------------------------------------------


def test_shares_are_rounded_down() -> None:
    account = _account({"A": [300.0] * 3})

    # 98% of 10 lakh, a tenth of it, at ₹300: 326.67 shares.
    tickets = diff(TargetPortfolio({"A": Decimal("0.1")}), account.snapshot(), {"A": 300.0})

    assert _orders(tickets) == [("A", "BUY", 326)]


def test_sells_come_before_buys() -> None:
    account = _account({"A": [100.0] * 3, "Z": [100.0] * 3}, Z=1000)

    tickets = diff(
        TargetPortfolio({"A": Decimal("0.1")}), account.snapshot(), {"A": 100.0, "Z": 100.0}
    )

    assert [(t.symbol, t.side) for t in tickets] == [("Z", "SELL"), ("A", "BUY")]


def test_a_change_under_the_minimum_value_makes_no_order() -> None:
    account = _account({"A": [100.0] * 3, "B": [100.0] * 3}, A=1000)
    snapshot, prices = account.snapshot(), {"A": 100.0, "B": 100.0}
    investable = exact(snapshot.equity) * Decimal("0.98")

    def orders(a: int, b: int) -> list[tuple[str, str, int]]:
        shares = {"A": a, "B": b}
        targets = {s: (n * 100 + 1) / investable for s, n in shares.items()}
        return _orders(diff(TargetPortfolio(targets), snapshot, prices))

    assert orders(991, 9) == []  # ₹900 each
    assert orders(990, 10) == [("A", "SELL", 10), ("B", "BUY", 10)]  # ₹1,000 each


def test_the_last_shares_are_sold_whatever_they_are_worth() -> None:
    account = _account({"A": [100.0] * 3}, A=2)

    assert _orders(diff(TargetPortfolio({}), account.snapshot(), {"A": 100.0})) == [
        ("A", "SELL", 2)
    ]


def test_a_target_already_reached_makes_no_order() -> None:
    account = _account({"A": [100.0] * 4})
    targets, prices = TargetPortfolio({"A": Decimal("0.5")}), {"A": 100.0}

    (ticket,) = diff(targets, account.snapshot(), prices)
    account.place_order(ticket)
    assert diff(targets, account.snapshot(), prices) == []  # waiting, not filled

    provider = account.provider
    assert isinstance(provider, FrameProvider)
    provider.advance()
    snapshot = account.snapshot()
    assert snapshot.positions
    assert diff(targets, snapshot, prices) == []  # filled


def test_only_the_rest_of_a_part_filled_order_counts_as_waiting() -> None:
    account = _account({"A": [100.0] * 3})
    account.place_order(OrderTicket(symbol="A", side="BUY", quantity=980))
    snapshot = account.snapshot()
    part = snapshot.orders[0].model_copy(update={"status": "PARTIAL", "filled_quantity": 400})
    snapshot = snapshot.model_copy(update={"orders": [part]})

    # 980 shares wanted, none in the positions here, and 580 still to come.
    assert _orders(diff(TargetPortfolio({"A": Decimal("0.1")}), snapshot, {"A": 100.0})) == [
        ("A", "BUY", 400)
    ]


def test_no_order_is_over_the_share_limit() -> None:
    """A stock at ₹1 reaches the limit on shares long before the one on value."""
    limits = LOOSE.model_copy(update={"max_quantity": 400})
    account = _account({"A": [1.0] * 5, "B": [1.0] * 5}, B=1000)
    account.set_limits(limits, operator="tester", reason="test")

    tickets = diff(TargetPortfolio({"A": Decimal("0.5")}), account.snapshot(), {"A": 1.0, "B": 1.0})

    assert _orders(tickets) == [
        ("B", "SELL", 400),
        ("B", "SELL", 400),
        ("B", "SELL", 200),
        ("A", "BUY", 400),
    ]
    assert all(account.place_order(t).status == "OPEN" for t in tickets)
