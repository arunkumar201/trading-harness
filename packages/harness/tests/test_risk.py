"""Each risk check on its own, the runner that fails closed, and what no approved order may do."""

from __future__ import annotations

import json
import time
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

import numpy as np
import pytest
from harness.paper import InstrumentRule, OrderTicket, PaperAccount, RiskLimits
from harness.risk import CHECKS, ReasonCode, RiskContext, decide
from harness.testing import FrameProvider, SessionClock, frame
from harness.tools import ToolError
from hypothesis import given, settings
from hypothesis import strategies as st

D = Decimal
PERSON = {"operator": "arun", "reason": "checked"}


def context(**changes: Any) -> RiskContext:
    """A buy that every check passes."""
    facts: dict[str, Any] = {
        "limits": RiskLimits(),
        "trading_state": "ACTIVE",
        "trading_state_reason": None,
        "symbol": "A",
        "side": "BUY",
        "quantity": 10,
        "price": D("100.00"),
        "trigger_price": None,
        "value": D("1000.00"),
        "charges": D("2.00"),
        "last": D("100.00"),
        "session": date(2024, 1, 1),
        "listed": True,
        "simulated_ok": True,
        "fresh": True,
        "equity": D("1000000.00"),
        "day_start_equity": D("1000000.00"),
        "peak_equity": D("1000000.00"),
        "free_cash": D("1000000.00"),
        "held": 0,
        "sellable": 0,
        "bought_this_session": 0,
        "sector": "IT",
        "symbol_exposure": D(0),
        "sector_exposure": D(0),
        "gross_exposure": D(0),
        "recent_orders": 0,
        "strategy_id": "s1",
        "strategy_fills": 0,
        "names": frozenset(),
    }
    return RiskContext(**{**facts, **changes})


LOT_OF_25 = RiskLimits(instrument_rules={"A": InstrumentRule(lot_size=25)})
SELL: dict[str, Any] = {"side": "SELL", "held": 10, "sellable": 10}

# The issue's checks, by number: what each one refuses, and an input it cannot do without.
CASES: list[tuple[str, dict[str, Any], ReasonCode, str]] = [
    ("1 state", {"trading_state": "HALTED"}, ReasonCode.TRADING_HALTED, "trading_state"),
    ("2 instrument", {"listed": False}, ReasonCode.NOT_TRADABLE, "listed"),
    ("3 price", {"fresh": False}, ReasonCode.PRICE_STALE, "fresh"),
    ("3 simulated", {"simulated_ok": False}, ReasonCode.SIMULATED_PRICE, "simulated_ok"),
    ("4 tick", {"price": D("100.01")}, ReasonCode.TICK_SIZE, "last"),
    ("4 lot", {"limits": LOT_OF_25}, ReasonCode.LOT_SIZE, "quantity"),
    ("4 band", {"price": D("120.05")}, ReasonCode.CIRCUIT_BAND, "last"),
    ("4 trigger", {"trigger_price": D("100.00")}, ReasonCode.TRIGGER_PASSED, "last"),
    ("5 quantity", {"quantity": 100_001}, ReasonCode.MAX_QUANTITY, "quantity"),
    ("5 value", {"value": D("200000.01")}, ReasonCode.MAX_ORDER_VALUE, "value"),
    ("6 collar", {"price": D("110.05")}, ReasonCode.PRICE_COLLAR, "limits"),
    ("7 cash", {"free_cash": D("1001.99")}, ReasonCode.INSUFFICIENT_CASH, "free_cash"),
    ("7 holding", {**SELL, "held": 0, "sellable": 0}, ReasonCode.NO_POSITION, "held"),
    ("7 T+1", {**SELL, "sellable": 9}, ReasonCode.NOT_SELLABLE, "sellable"),
    ("8 stocks", {"names": frozenset("BCDEFGHIJK")}, ReasonCode.MAX_POSITIONS, "names"),
    ("8 stock", {"symbol_exposure": D("249001")}, ReasonCode.MAX_POSITION, "symbol_exposure"),
    ("8 sector", {"sector_exposure": D("499001")}, ReasonCode.MAX_SECTOR, "sector_exposure"),
    ("8 gross", {"gross_exposure": D("999001")}, ReasonCode.MAX_GROSS, "gross_exposure"),
    ("9 loss", {"equity": D("970000")}, ReasonCode.DAILY_LOSS, "day_start_equity"),
    ("9 drawdown", {"peak_equity": D("1250000")}, ReasonCode.DRAWDOWN, "peak_equity"),
    ("10 rate", {"recent_orders": 5}, ReasonCode.ORDER_RATE, "recent_orders"),
    ("repeats", {"strategy_fills": 20}, ReasonCode.STRATEGY_PAUSED, "strategy_fills"),
]


def code(c: RiskContext) -> ReasonCode | None:
    denial = decide(c)
    return denial.code if denial else None


@pytest.mark.parametrize("changes", [{}, SELL, {"price": None}])
def test_a_good_order_passes_every_check(changes: dict[str, Any]) -> None:
    assert [check(context(**changes)) for check in CHECKS] == [None] * len(CHECKS)
    assert code(context(**changes)) is None


@pytest.mark.parametrize(("name", "changes", "expected", "needed"), CASES)
def test_each_check_passes_fails_and_refuses_a_missing_input(
    name: str, changes: dict[str, Any], expected: ReasonCode, needed: str
) -> None:
    side = SELL if changes.get("side") == "SELL" else {}
    assert code(context(**side)) is None
    assert code(context(**changes)) == expected
    missing = code(context(**{**side, needed: None}))
    # A stock without a price today isn't a fault of ours, so it has a reason of its own.
    assert missing == (ReasonCode.NOT_TRADABLE if needed == "last" else ReasonCode.INPUT_MISSING)


@pytest.mark.parametrize(
    "changes",
    [
        {"value": D("NaN")},
        {"value": float("nan")},  # a float NaN compares as False with every limit
        {"equity": D("Infinity")},
        {"gross_exposure": D("-1000000")},
        {"symbol_exposure": None},
        {"charges": D("-1000")},
        {"quantity": 0},
        {"quantity": -10},
        {"recent_orders": -1},
        {"price": D("NaN")},
        {"last": D(0)},
        {**SELL, "side": None},
        {**SELL, "side": "sell"},  # only an exact BUY or SELL is a side
        {"trading_state": "active"},
        {"fresh": "no"},  # text is true in Python, whatever it says
        {"listed": 1},
        {"simulated_ok": "false"},
        {"symbol": ""},
        {"symbol": None},
        {"session": None},
        {"held": -1},
        {"bought_this_session": -1},
        {"day_start_equity": D(-1)},
        {"peak_equity": D(-1)},
        {"names": ["A"]},
    ],
)
def test_unreadable_inputs_deny(changes: dict[str, Any]) -> None:
    assert code(context(**changes)) == ReasonCode.INPUT_MISSING


@pytest.mark.parametrize(
    ("changes", "limit", "actual"),
    [
        ({"trading_state": "HALTED"}, None, "HALTED"),
        ({"limits": LOT_OF_25}, 25, 10),
        ({"price": D("100.01")}, D("0.05"), D("100.01")),
        ({"price": D("120.05")}, D(120), D("120.05")),
        ({"price": D("79.95")}, D(80), D("79.95")),
        ({"trigger_price": D("99.00")}, D(100), D(99)),
        ({"quantity": 100_001}, 100_000, 100_001),
        ({"value": D("200000.01")}, D(200_000), D("200000.01")),
        ({"price": D("110.05")}, D(110), D("110.05")),
        ({"price": D("89.95")}, D(90), D("89.95")),
        ({"equity": D(970_000)}, D(30_000), D(30_000)),
        ({"peak_equity": D(1_250_000)}, D(250_000), D(250_000)),
        ({"recent_orders": 5}, 5, 6),
        ({"strategy_fills": 20}, 20, 21),
        ({**SELL, "sellable": 9}, 9, 10),
        ({"free_cash": D("1001.99")}, D("1001.99"), D(1002)),
        ({"names": frozenset("BCDEFGHIJK")}, 10, 11),
        ({"symbol_exposure": D(249_001)}, D(250_000), D(250_001)),
        ({"gross_exposure": D(999_001)}, D(1_000_000), D(1_000_001)),
    ],
)
def test_a_denial_holds_the_limit_the_actual_value_and_the_version(
    changes: dict[str, Any], limit: Decimal | int | None, actual: Decimal | int | str
) -> None:
    c = context(**changes)
    c = replace(c, limits=c.limits.model_copy(update={"version": 7}))
    denial = decide(c)
    assert denial is not None
    assert (denial.limit, denial.actual, denial.limits_version) == (limit, actual, 7)


def test_the_event_of_a_denied_order_holds_the_numbers() -> None:
    acc = account({"A": [100, 100]}, limits=RiskLimits(max_quantity=9))
    order = acc.place_order(OrderTicket(symbol="A", side="BUY", quantity=10))
    assert order.reason_code == "MAX_QUANTITY"
    (event,) = acc.drain_events()
    assert event.payload["denial"] == {
        "code": "MAX_QUANTITY",
        "limit": "9",
        "actual": "10",
        "limits_version": 1,
    }


def test_a_check_that_raises_denies() -> None:
    def broken(c: RiskContext) -> None:
        raise RuntimeError("bug")

    denial = decide(context(), (broken,))
    assert denial is not None and denial.code == ReasonCode.INPUT_MISSING


def account(prices: dict[str, list[float]], **kwargs: Any) -> PaperAccount:
    provider = FrameProvider(frame(prices), 1)
    return PaperAccount(provider, clock=SessionClock(provider), **kwargs)


def test_an_order_key_is_checked_once() -> None:
    acc = account({"A": [100, 100]})
    order = OrderTicket(symbol="A", side="BUY", quantity=1, client_order_id="k")
    first = acc.place_order(order)
    acc.set_kill_switch(True, "stop")
    assert acc.place_order(order).id == first.id
    # No key, or a new one, is a new order and meets the checks again.
    for key in (None, "other"):
        again = acc.place_order(order.model_copy(update={"client_order_id": key}))
        assert again.reason_code == "TRADING_HALTED"


@pytest.mark.parametrize("denied", [False, True])
def test_an_order_key_is_never_used_again_when_its_order_is_no_longer_kept(
    monkeypatch: pytest.MonkeyPatch, denied: bool
) -> None:
    monkeypatch.setattr("harness.paper.KEEP_ORDERS", 2)
    acc = account({"A": [100, 100]})
    order = OrderTicket(symbol="A", side="BUY", quantity=1, client_order_id="k")
    if denied:
        acc.set_limits(RiskLimits(instrument_rules={"A": InstrumentRule(tradable=False)}), **PERSON)
    first = acc.place_order(order)
    assert first.status == ("REJECTED" if denied else "OPEN")
    if not denied:
        acc.cancel_order(first.id)
    acc.set_limits(RiskLimits(), **PERSON)
    for key in ("x", "y"):
        acc.place_order(order.model_copy(update={"client_order_id": key}))
    assert first.id not in {o.id for o in acc.snapshot().orders}
    state = json.loads(json.dumps(acc.to_state()))
    acc = PaperAccount.from_state(state, acc.provider, clock=acc._clock)
    assert acc.to_state() == state
    with pytest.raises(ToolError, match="already used"):
        acc.place_order(order)
    assert acc.to_state() == state  # nothing was placed

    del state["old_client_ids"]  # an account saved before this was kept
    assert PaperAccount.from_state(state, acc.provider, clock=acc._clock).trading_state == "ACTIVE"


@pytest.mark.parametrize(
    ("limits", "prices", "expected"),
    [
        ({"max_quantity": 9}, [100, 100], "MAX_QUANTITY"),
        ({"max_order_value": 999}, [100, 100], "MAX_ORDER_VALUE"),
        ({"max_order_value": 1100}, [100, 115], "MAX_ORDER_VALUE"),  # the price moved
        ({"instrument_rules": {"A": InstrumentRule(tradable=False)}}, [100, 100], "NOT_TRADABLE"),
    ],
)
def test_a_waiting_buy_meets_size_and_tradable_again(
    limits: dict[str, Any], prices: list[float], expected: str
) -> None:
    acc = account({"A": prices})
    acc.place_order(OrderTicket(symbol="A", side="BUY", quantity=10))
    acc.set_limits(RiskLimits(**limits), **PERSON)
    acc.provider.advance()
    order = acc.snapshot().orders[0]
    assert (order.status, order.reason_code) == ("CANCELLED", expected)


@pytest.mark.parametrize(
    ("limits", "status"),
    [
        ({"instrument_rules": {"A": InstrumentRule(tradable=False)}}, "CANCELLED"),
        ({"max_order_value": 1, "max_quantity": 1}, "COMPLETE"),  # an exit is not held back
    ],
)
def test_a_waiting_sell_stops_for_a_switched_off_stock_but_not_for_a_size_limit(
    limits: dict[str, Any], status: str
) -> None:
    acc = account({"A": [100, 100, 100, 100]})
    acc.place_order(OrderTicket(symbol="A", side="BUY", quantity=10))
    for _ in range(2):
        acc.provider.advance()
        acc.refresh()
    sell = acc.place_order(OrderTicket(symbol="A", side="SELL", quantity=10))
    assert sell.status == "OPEN"
    acc.set_limits(RiskLimits(**limits), **PERSON)
    acc.provider.advance()
    assert next(o for o in acc.snapshot().orders if o.id == sell.id).status == status


@pytest.mark.parametrize(
    "bad", [{"max_orders_per_second": 100}, {"max_position_pct": float("nan")}]
)
def test_unvalidated_limits_are_not_accepted(bad: dict[str, Any]) -> None:
    acc = account({"A": [100, 100]})
    with pytest.raises(ValueError):
        acc.set_limits(RiskLimits().model_copy(update=bad), **PERSON)
    assert acc.limits == RiskLimits()


def paise(low: int, high: int) -> st.SearchStrategy[Decimal]:
    return st.integers(low * 100, high * 100).map(lambda n: D(n) / 100)


@st.composite
def cases(draw: st.DrawFn) -> RiskContext:
    """Mostly comfortable facts, each sometimes anything, so that many orders are approved."""

    def mostly(good: Any, wild: st.SearchStrategy[Any]) -> Any:
        return draw(wild) if draw(st.integers(0, 7)) == 0 else good

    def pct() -> float:
        return float(mostly(100.0, st.sampled_from([1.0, 10.0, 25.0])))

    limits = RiskLimits(
        max_order_value=mostly(500_000, st.integers(1_000, 100_000)),
        max_quantity=mostly(5_000, st.integers(1, 1_000)),
        max_position_pct=pct(),
        max_sector_pct=pct(),
        max_gross_exposure_pct=pct(),
        max_open_positions=mostly(10, st.integers(1, 3)),
        max_daily_loss=mostly(100_000, st.integers(1, 50_000)),
        max_drawdown_pct=pct(),
        price_collar_pct=pct(),
        circuit_band_pct=pct(),
        max_orders_per_second=draw(st.integers(1, 9)),
        max_auto_fills_per_strategy=draw(st.integers(1, 20)),
    )
    quantity = draw(st.integers(1, 2_000))
    price = D(mostly(2_000, st.integers(1_600, 2_400))) / 20  # 80 to 120, on the tick
    held = mostly(2_000, st.integers(0, 2_000))
    exposure = draw(paise(0, 50_000))
    sector = exposure + draw(paise(0, 50_000))
    day_start = draw(paise(990_000, 1_000_000))
    return context(
        limits=limits,
        trading_state=mostly("ACTIVE", st.sampled_from(["REDUCING", "HALTED"])),
        side=draw(st.sampled_from(["BUY", "SELL"])),
        quantity=quantity,
        price=draw(st.sampled_from([None, price])),
        value=price * quantity,
        charges=draw(paise(0, 500)),
        fresh=mostly(True, st.just(False)),
        equity=mostly(day_start, paise(900_000, 1_100_000)),
        day_start_equity=day_start,
        peak_equity=mostly(day_start, paise(900_000, 1_200_000)),
        free_cash=mostly(D(1_000_000), paise(0, 300_000)),
        held=held,
        sellable=mostly(held, st.integers(0, held)),
        symbol_exposure=exposure,
        sector_exposure=sector,
        gross_exposure=sector + draw(paise(0, 900_000)),
        recent_orders=mostly(0, st.integers(0, 12)),
        strategy_fills=mostly(0, st.integers(0, 25)),
        names=frozenset(draw(st.sets(st.sampled_from("ABCDEF")))),
    )


def test_no_approved_order_breaks_a_limit() -> None:
    approved = {"BUY": 0, "SELL": 0}

    @settings(max_examples=2000, deadline=None, derandomize=True, database=None)
    @given(cases())
    def never_breaks(c: RiskContext) -> None:
        denial = decide(c)
        assert decide(c) == denial  # the same input, the same answer
        if denial is None:
            approved[c.side] += 1
            assert_within_limits(c)

    never_breaks()
    assert min(approved.values()) > 100, approved  # or the property proves little


def assert_within_limits(c: RiskContext) -> None:
    limits = c.limits
    assert c.fresh and c.trading_state != "HALTED"
    assert c.quantity <= limits.max_quantity
    assert c.value <= D(str(limits.max_order_value))
    assert c.recent_orders < limits.max_orders_per_second <= 9
    assert c.strategy_fills < limits.max_auto_fills_per_strategy
    assert c.last is not None
    if c.price is not None:
        for pct in (limits.price_collar_pct, limits.circuit_band_pct):
            assert abs(c.price - c.last) * 100 <= c.last * D(str(pct))
    if c.trading_state == "ACTIVE":
        assert c.day_start_equity - c.equity < D(str(limits.max_daily_loss))
        assert (c.peak_equity - c.equity) * 100 < c.peak_equity * D(str(limits.max_drawdown_pct))
    if c.side == "SELL":
        assert c.quantity <= c.sellable <= c.held
        return
    assert c.trading_state == "ACTIVE"
    assert c.value + c.charges <= c.free_cash
    assert c.symbol in c.names or len(c.names) < limits.max_open_positions
    for before, pct in (
        (c.symbol_exposure, limits.max_position_pct),
        (c.sector_exposure, limits.max_sector_pct),
        (c.gross_exposure, limits.max_gross_exposure_pct),
    ):
        assert (before + c.value) * 100 <= c.equity * D(str(pct))


def test_decision_time() -> None:
    """Target: p99 under 2 ms for one decision. Reported, not a gate. Run with ``-s``."""
    acc = account({s: [100, 100] for s in "ABCDEFGHI"}, limits=RiskLimits(max_orders_per_second=9))
    for symbol in "ABCDEFGH":
        acc.place_order(OrderTicket(symbol=symbol, side="BUY", quantity=1))
    facts = context()
    ticket = OrderTicket(symbol="I", side="BUY", quantity=1)
    for name, run in (("checks", lambda: decide(facts)), ("preview", lambda: acc.preview(ticket))):
        times = []
        for _ in range(1000):
            begin = time.perf_counter()
            run()
            times.append((time.perf_counter() - begin) * 1000)
        p50, p95, p99 = np.percentile(times, [50, 95, 99])
        print(f"\nrisk {name}: p50 {p50:.3f} ms, p95 {p95:.3f} ms, p99 {p99:.3f} ms")
