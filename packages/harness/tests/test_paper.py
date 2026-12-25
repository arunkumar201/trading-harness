from __future__ import annotations

import inspect
import json
from dataclasses import replace
from datetime import UTC, datetime, time
from decimal import Decimal

import harness.paper
import pytest
from harness.market import UnknownSymbol
from harness.paper import (
    FinishedOrders,
    OrderIdReused,
    OrderTicket,
    OrderView,
    PaperAccount,
    RiskLimits,
)
from harness.risk.state import Actor, ActorKind
from harness.testing import FrameProvider, SessionClock, frame
from harness.tools import ToolError
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

ARUN = Actor(ActorKind.PERSON, "arun", admin=True, fresh_login=True)
LOOSE = RiskLimits(
    max_order_value=1e9,
    max_quantity=10_000_000,
    max_position_pct=100,
    max_sector_pct=100,
    max_open_positions=99,
    max_daily_loss=1e9,
    max_drawdown_pct=100,
    price_collar_pct=100,
    circuit_band_pct=100,
)


def account(
    prices: dict[str, list[float]], visible: int = 1, limits: RiskLimits = LOOSE, **kwargs: object
) -> PaperAccount:
    provider = FrameProvider(frame(prices), visible)
    return PaperAccount(provider, limits=limits, clock=SessionClock(provider), **kwargs)


def reload(acc: PaperAccount) -> PaperAccount:
    saved = json.loads(json.dumps(acc.to_state(), allow_nan=False))
    again = PaperAccount.from_state(saved, acc.provider, clock=acc._clock)
    assert again.to_state() == saved
    assert again.pending_events == ()
    return again


def buy(symbol: str = "A", quantity: int = 10, **kwargs: object) -> OrderTicket:
    return OrderTicket(symbol=symbol, side="BUY", quantity=quantity, **kwargs)


def sell(symbol: str = "A", quantity: int = 10, **kwargs: object) -> OrderTicket:
    return OrderTicket(symbol=symbol, side="SELL", quantity=quantity, **kwargs)


def filled(acc: PaperAccount, ticket: OrderTicket) -> OrderView:
    """Place an order, then let the next session's close try it."""
    placed = acc.place_order(ticket)
    acc.provider.advance()
    return next(o for o in acc.snapshot().orders if o.id == placed.id)


def reconcile(acc: PaperAccount) -> None:
    assert acc.reconcile() == []
    book = acc._book
    cost = sum((p.cost for p in book.positions.values()), Decimal(0))
    assert book.cash + cost + book.charges - book.realised == acc.starting_cash
    assert book.cash >= 0
    for symbol, position in book.positions.items():
        assert position.quantity > 0
        assert position.cost >= 0
        assert 0 <= acc._sellable(symbol, book.session) <= position.quantity


def test_buy_pays_slippage_and_charges() -> None:
    acc = account({"A": [100, 100]})
    order = filled(acc, buy(quantity=100))
    assert order.status == "COMPLETE"
    assert order.average_price == Decimal("100.05")
    # On 2 January 2024: STT 10.01 + exchange 0.34 + SEBI 0.01 + GST 0.06 + stamp 1.50
    assert order.charges == Decimal("11.92")
    assert acc.snapshot().cash == 1_000_000 - 10_005 - Decimal("11.92")
    reconcile(acc)


def test_shares_bought_today_settle_next_session() -> None:
    acc = account({"A": [100, 100, 110, 110]})
    filled(acc, buy())
    assert acc.snapshot().positions[0].sellable_quantity == 0
    refused = acc.place_order(sell())
    assert refused.status == "REJECTED"
    assert "settle next session" in refused.reason
    acc.provider.advance()
    assert acc.snapshot().positions[0].sellable_quantity == 10
    assert filled(acc, sell()).status == "COMPLETE"
    snapshot = acc.snapshot()
    assert snapshot.positions == []
    assert snapshot.realised_pnl == 10 * (Decimal("109.9") - Decimal("100.05"))
    reconcile(acc)


def test_an_id_used_again_for_another_order_is_refused() -> None:
    acc = account({"A": [100, 100]})
    first = acc.place_order(buy(client_order_id="one"))
    assert acc.place_order(buy("a", client_order_id="one")).id == first.id
    others = [
        buy(quantity=11, client_order_id="one"),
        sell(client_order_id="one"),
        buy("B", client_order_id="one"),
        buy(order_type="LIMIT", price=99, client_order_id="one"),
    ]
    for other in others:
        with pytest.raises(OrderIdReused, match="another order"):
            acc.place_order(other)
    assert len(acc.snapshot().orders) == 1


def test_cannot_sell_what_is_not_held() -> None:
    assert "don't hold" in account({"A": [100]}).place_order(sell()).reason


def test_waiting_sells_reserve_shares() -> None:
    acc = account({"A": [100, 100, 100]})
    acc.place_order(buy())
    acc.provider.advance(2)
    assert acc.place_order(sell(quantity=6, order_type="LIMIT", price=120)).status == "OPEN"
    assert "You can sell 4 of your 10" in acc.place_order(sell(quantity=5)).reason


def test_buying_power_includes_charges_and_waiting_orders() -> None:
    acc = account({"A": [100, 100]}, starting_cash=10_005)
    assert "with charges" in acc.place_order(buy(quantity=100)).reason
    assert acc.place_order(buy(quantity=60, order_type="LIMIT", price=90)).status == "OPEN"
    assert acc.place_order(buy(quantity=60)).status == "REJECTED"
    assert acc.place_order(buy(quantity=40)).status == "OPEN"


def test_limit_waits_then_fills_no_worse_than_limit() -> None:
    acc = account({"A": [100, 97, 94]})
    order = acc.place_order(buy(order_type="LIMIT", price=95))
    assert order.status == "OPEN"
    acc.provider.advance()
    assert acc.snapshot().orders[0].status == "OPEN"
    acc.provider.advance()
    filled = acc.snapshot().orders[0]
    assert (filled.status, filled.average_price) == ("COMPLETE", 94)
    reconcile(acc)


def test_a_sell_limit_waits_then_fills_no_worse_than_limit() -> None:
    acc = account({"A": [100, 100, 100, 103, 106]})
    filled(acc, buy())
    acc.provider.advance()
    order = acc.place_order(sell(order_type="LIMIT", price=105))
    acc.provider.advance()
    assert acc.snapshot().orders[0].status == "OPEN"
    acc.provider.advance()
    sold = acc.snapshot().orders[0]
    assert (sold.id, sold.status, sold.average_price) == (order.id, "COMPLETE", 106)
    reconcile(acc)


def test_skipped_sessions_are_replayed_in_order() -> None:
    acc = account({"A": [100, 90, 100]})
    acc.place_order(buy(order_type="LIMIT", price=95))
    acc.provider.advance(2)
    assert acc.snapshot().orders[0].average_price == 90


def test_stop_market_waits_for_trigger() -> None:
    acc = account({"A": [100, 100, 98, 94]})
    acc.place_order(buy())
    acc.provider.advance(2)
    stop = acc.place_order(sell(order_type="SL-M", trigger_price=95))
    assert stop.status == "OPEN"
    acc.provider.advance()
    filled = acc.snapshot().orders[0]
    assert filled.status == "COMPLETE"
    assert filled.average_price == Decimal("93.95")


def test_stop_limit_becomes_a_limit_after_the_trigger() -> None:
    acc = account({"A": [100, 110, 104]})
    acc.place_order(buy(order_type="SL", trigger_price=105, price=106))
    acc.provider.advance()
    assert acc.snapshot().orders[0].status == "OPEN"
    acc = reload(acc)
    acc.provider.advance()
    assert acc.snapshot().orders[0].average_price == 104


def test_trigger_already_passed_is_refused() -> None:
    acc = account({"A": [100]})
    assert "above" in acc.place_order(buy(order_type="SL-M", trigger_price=100)).reason


def test_gapped_stop_buy_is_cancelled_when_cash_runs_out() -> None:
    acc = account({"A": [100, 190]}, starting_cash=12_000)
    assert acc.place_order(buy(quantity=100, order_type="SL-M", trigger_price=110)).status == "OPEN"
    acc.provider.advance()
    order = acc.snapshot().orders[0]
    assert order.status == "CANCELLED"
    assert order.reason_code == "INSUFFICIENT_CASH"
    reconcile(acc)


def test_cancel() -> None:
    acc = account({"A": [100]})
    order = acc.place_order(buy(order_type="LIMIT", price=90))
    assert acc.cancel_order(order.id).status == "CANCELLED"
    with pytest.raises(ToolError, match="already cancelled"):
        acc.cancel_order(order.id)
    with pytest.raises(ToolError, match="no paper order"):
        acc.cancel_order("nope")


def test_same_client_id_returns_the_first_order() -> None:
    acc = account({"A": [100, 100]})
    first = acc.place_order(buy(client_order_id="x1"))
    assert acc.place_order(buy(client_order_id="x1")) == first
    again = reload(acc)
    assert again.place_order(buy(client_order_id="x1")) == first
    again.provider.advance()
    assert again.snapshot().positions[0].quantity == 10


def test_risk_limits() -> None:
    prices = {s: [100.0] for s in "ABCDEFGHIJKL"}
    acc = account(prices, limits=RiskLimits(max_order_value=200_000))
    assert "limit for one order" in acc.place_order(buy(quantity=2001)).reason
    assert acc.place_order(buy(quantity=1900)).status == "OPEN"
    assert "25% limit" in acc.place_order(buy(quantity=1000)).reason
    for symbol in "BCDEFGHIJ":
        waiting = buy(symbol, 1, order_type="LIMIT", price=95)
        assert acc.place_order(waiting).status == "OPEN"
    assert "10 stocks" in acc.place_order(buy("K", 1)).reason


def test_daily_loss_stops_trading() -> None:
    prices = {"A": [100, 100, 81, 81, 81], "B": [100] * 5}
    acc = account(prices, limits=RiskLimits())
    filled(acc, buy(quantity=1900))
    acc.place_order(buy("B", 1, order_type="LIMIT", price=95))
    acc.provider.advance()
    snapshot = acc.snapshot()
    assert snapshot.trading_state == "HALTED"
    assert snapshot.kill_switch.engaged
    assert [o.status for o in snapshot.orders] == ["CANCELLED", "COMPLETE"]
    assert "stopped" in acc.place_order(sell(quantity=1)).reason
    # A person can let positions shrink the same session, but not start trading again.
    with pytest.raises(ToolError, match="REDUCING now"):
        acc.set_kill_switch(False, "go on", actor=ARUN)
    acc.set_trading_state("REDUCING", actor=ARUN, reason="get out")
    assert acc.place_order(sell(quantity=1)).status == "OPEN"
    assert acc.place_order(buy(quantity=1)).reason_code == "TRADING_REDUCING"
    acc.provider.advance()
    acc.set_trading_state("ACTIVE", actor=ARUN, reason="new day")
    assert acc.place_order(buy(quantity=1)).status == "OPEN"


def test_waiting_buys_do_not_fill_on_the_crash_that_stops_trading() -> None:
    acc = account({"A": [100, 100, 80], "B": [100, 100, 90]}, limits=RiskLimits())
    filled(acc, buy(quantity=1900))
    acc.place_order(buy("B", 1, order_type="LIMIT", price=95))
    acc.provider.advance()
    assert acc.snapshot().orders[0].status == "CANCELLED"


def test_kill_switch_by_hand() -> None:
    acc = account({"A": [100]})
    acc.place_order(buy(order_type="LIMIT", price=90))
    snapshot = acc.set_kill_switch(True, "lunch")
    assert snapshot.kill_switch.model_dump() == {"engaged": True, "reason": "lunch"}
    assert snapshot.orders[0].status == "CANCELLED"
    assert "lunch" in acc.place_order(buy()).reason
    blank = replace(ARUN, id=" ")
    for actor, reason in [(None, "back"), (ARUN, None), (blank, "back")]:
        with pytest.raises(ToolError, match="name of the person"):
            acc.set_kill_switch(False, reason, actor=actor)
    assert acc.trading_state == "HALTED"
    assert not acc.set_kill_switch(False, "back", actor=ARUN).kill_switch.engaged
    assert acc.place_order(buy()).status == "OPEN"


def test_symbol_problems() -> None:
    acc = account({"A": [100, 100], "B": [100, float("nan")]}, visible=2)
    with pytest.raises(UnknownSymbol):
        acc.place_order(buy("ZZZ"))
    refused = acc.place_order(buy("B"))
    assert (refused.status, refused.reason_code) == ("REJECTED", "NOT_TRADABLE")


@pytest.mark.parametrize(
    "extra",
    [
        {"order_type": "LIMIT"},
        {"price": 10},
        {"order_type": "SL-M"},
        {"order_type": "SL", "price": 90, "trigger_price": 95},
        {"order_type": "LIMIT", "price": float("inf")},
        {"order_type": "LIMIT", "price": -1},
        {"quantity": 0},
        {"quantity": True},
        {"order_type": "LIMIT", "price": True},
        {"live": True},
    ],
)
def test_malformed_tickets(extra: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        OrderTicket(**{"symbol": "A", "side": "BUY", "quantity": 1, **extra})


def test_no_way_to_a_real_broker() -> None:
    source = inspect.getsource(harness.paper)
    for word in ("oq_broker", "httpx", "requests", "socket", "urllib", "websocket"):
        assert f"import {word}" not in source


ACTION = st.tuples(
    st.sampled_from(["order", "order", "order", "cancel", "next", "reload"]),
    st.sampled_from(["A", "B", "C"]),
    st.sampled_from(["BUY", "BUY", "SELL"]),
    st.sampled_from([5, 10, 10, 3000]) | st.integers(1, 3000),
    st.sampled_from(["MARKET", "LIMIT", "SL", "SL-M"]),
    st.sampled_from([0.95, 1.05]) | st.floats(0.7, 1.3),
)
# Mostly a narrow range, so that waiting orders often fill.
PRICE = st.floats(80, 120) | st.floats(0.05, 5000)


@settings(max_examples=400, deadline=None, database=None)
@given(
    prices=st.lists(st.tuples(PRICE, PRICE, PRICE), min_size=12, max_size=12),
    actions=st.lists(ACTION, max_size=40),
    costs=st.sampled_from(["zerodha", "full_service"]),
)
def test_books_always_reconcile(prices: list, actions: list, costs: str) -> None:
    columns = {s: [round(row[i], 2) for row in prices] for i, s in enumerate("ABC")}
    acc = account(columns, starting_cash=500_000, costs=costs)
    for symbol in "ABC":  # settled shares from the start, so sells are tried too
        acc.place_order(buy(symbol))
    acc.provider.advance()
    for kind, symbol, side, quantity, order_type, ratio in actions:
        if kind == "next":
            acc.provider.advance()
            acc.refresh()
        elif kind == "reload":
            before = acc.snapshot()
            acc.drain_events()
            acc = reload(acc)
            assert acc.snapshot() == before
        elif kind == "cancel":
            waiting = [o for o in acc.snapshot().orders if o.status == "OPEN"]
            if waiting:
                acc.cancel_order(waiting[0].id)
        else:
            near = max(round(round(columns[symbol][0] * ratio / 0.05) * 0.05, 2), 0.05)
            extra = {}
            if order_type in ("LIMIT", "SL"):
                extra["price"] = near
            if order_type in ("SL", "SL-M"):
                extra["trigger_price"] = near
            acc.place_order(
                OrderTicket(
                    symbol=symbol, side=side, quantity=quantity, order_type=order_type, **extra
                )
            )
        reconcile(acc)
    snapshot = acc.snapshot()
    total = (
        snapshot.starting_cash
        + snapshot.realised_pnl
        + snapshot.unrealised_pnl
        - snapshot.charges_paid
    )
    assert snapshot.equity == total


def test_money_is_exact_text_in_json() -> None:
    acc = account({"A": [100, 100]}, starting_cash=Decimal("9007199254740993.01"))
    filled(acc, buy(quantity=100))
    shown = json.loads(acc.snapshot().model_dump_json())
    # A JSON number would arrive as 9007199254729...: a float has no room for these paise.
    assert shown["starting_cash"] == "9007199254740993.01"
    assert shown["cash"] == "9007199254730976.09"
    (order,), (position,) = shown["orders"], shown["positions"]
    assert (order["average_price"], order["charges"], order["price"]) == ("100.05", "11.92", None)
    assert (position["market_value"], position["unrealised_pnl"]) == ("10000.00", "-5.00")
    assert (shown["limits"]["max_order_value"], shown["limits"]["tick_size"]) == (
        "1000000000.00",
        "0.05",
    )


@pytest.mark.parametrize("price", [95.05, "95.05", Decimal("95.05")])
def test_a_price_may_come_as_text_or_as_a_number(price: object) -> None:
    ticket = OrderTicket.model_validate(
        {"symbol": "A", "side": "BUY", "quantity": 1, "order_type": "LIMIT", "price": price}
    )
    assert ticket.price == Decimal("95.05")
    assert json.loads(ticket.model_dump_json())["price"] == "95.05"


@pytest.mark.parametrize("price", ["NaN", "Infinity", "1e-300", "0", "-1", "ten", "10000001"])
def test_a_price_that_is_no_price_is_refused(price: str) -> None:
    with pytest.raises(ValidationError):
        OrderTicket(symbol="A", side="BUY", quantity=1, order_type="LIMIT", price=price)


def test_an_order_says_at_which_close_it_filled_also_after_a_restart() -> None:
    acc = account({"A": [100, 97, 94, 94]})
    acc.place_order(buy(order_type="LIMIT", price=95))
    acc.provider.advance()
    assert acc.snapshot().orders[0].filled_at is None
    acc.provider.advance()
    session = acc.snapshot().as_of
    close = datetime.combine(session, time(10), tzinfo=UTC)  # 15:30 in India
    assert acc.snapshot().orders[0].filled_at == close
    acc.provider.advance()
    assert reload(acc).snapshot().orders[0].filled_at == close


def test_an_order_filled_before_the_close_was_kept_still_loads_and_saves_the_same() -> None:
    acc = account({"A": [100, 100]})
    acc.place_order(buy())
    acc.provider.advance()
    acc.snapshot()
    state = acc.to_state()
    del state["orders"][0]["filled_at"]
    again = PaperAccount.from_state(state, acc.provider)
    assert again.snapshot().orders[0].filled_at is None
    assert again.to_state()["orders"] == state["orders"]


_STEP = st.tuples(
    st.sampled_from(["place", "place", "place", "cancel", "next", "limits"]),
    st.sampled_from(["A", "B"]),
    st.sampled_from(["BUY", "SELL"]),
    st.integers(1, 400),
    st.sampled_from([None, 90, 100, 110]),
    st.integers(0, 30),
)


@settings(deadline=None, max_examples=60)
@given(st.lists(_STEP, max_size=25))
def test_remembering_finished_orders_changes_no_result(steps: list[tuple[object, ...]]) -> None:
    """The way the app runs it, loading the account for each step, against a full rebuild."""
    prices = {
        "A": [100, 104, 91, 112, 99, 100, 95, 108] * 4,
        "B": [50, 52, 49, 55, 61, 47, 50, 53] * 4,
    }
    limits = RiskLimits(max_order_value=30_000, max_position_pct=5, max_daily_loss=1_000)
    known = FinishedOrders()
    results = []
    for finished in (known, None):
        acc = account(prices, limits=limits)
        provider, clock, saved = acc.provider, acc._clock, acc.to_state()
        seen: list[object] = []
        for n, (what, symbol, side, quantity, price, pick) in enumerate(steps):
            if finished is None:
                saved = json.loads(json.dumps(saved))
            acc = PaperAccount.from_state(saved, provider, clock=clock, finished=finished)
            try:
                if what == "place":
                    ticket = OrderTicket(
                        symbol=symbol,
                        side=side,
                        quantity=quantity,
                        order_type="LIMIT" if price else "MARKET",
                        price=price,
                        client_order_id=f"key-{pick}" if pick % 2 else f"new-{n}",
                    )
                    seen.append(acc.place_order(ticket).model_dump(mode="json"))
                elif what == "cancel" and saved["orders"]:
                    order_id = saved["orders"][pick % len(saved["orders"])]["id"]
                    seen.append(acc.cancel_order(order_id).model_dump(mode="json"))
                elif what == "limits":
                    looser = limits.model_copy(update={"max_order_value": Decimal(quantity * 100)})
                    acc.set_limits(looser, operator="arun", reason="test")
                elif what == "next":
                    provider.advance()
            except ToolError as error:
                seen.append(str(error))
            seen.append(acc.snapshot().model_dump(mode="json"))
            saved = acc.to_state()
            seen += [json.loads(json.dumps(saved)), [e.id for e in acc.drain_events()]]
            assert acc.reconcile() == []
        results.append(seen)
    assert results[0] == results[1]


def test_a_finished_order_read_from_elsewhere_is_built_in_full() -> None:
    known = FinishedOrders()
    acc = account({"A": [100, 100]}, finished=known)
    acc.cancel_order(acc.place_order(buy()).id)
    (saved,) = acc.to_state()["orders"]
    assert known.order(saved) is known.order(saved)
    other = known.order({**saved, "reason": "written by another process"})
    assert other.reason == "written by another process"
    assert known.order(saved).reason != other.reason
