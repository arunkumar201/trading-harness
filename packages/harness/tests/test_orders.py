"""The order aggregate: built from events, partial fills and the legal-step table."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from harness.events import DomainEvent, EventType
from harness.orders import (
    TRANSITIONS,
    IllegalTransition,
    Order,
    OrderState,
    OrderTicket,
    OverfillError,
)
from harness.paper import PaperAccount
from harness.testing import FrameProvider, SessionClock, frame
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

AT = datetime(2025, 1, 6, 12, tzinfo=UTC)


def event(kind: EventType, number: int, **payload: Any) -> DomainEvent:
    return DomainEvent(
        id=f"e{number}",
        sequence=number,
        type=kind,
        at=AT,
        account_id="a",
        payload={"order_id": "o1", **payload},
    )


def fill(number: int, quantity: int, price: str, **payload: Any) -> DomainEvent:
    facts = {"order_id": "o1", "quantity": quantity, "price": price, "charges": "1.00"}
    return event("OrderFilled", number, entry={"sequence": number, "fill": facts}, **payload)


def create(quantity: int = 100) -> Order:
    return Order.create(
        OrderTicket(symbol="a", side="BUY", quantity=quantity),
        order_id="o1",
        account_id="a",
        event_id="e0",
        sequence=1,
        at=AT,
        limits_version=1,
        last_price=Decimal("100"),
    )


def accepted() -> Order:
    return create().apply(event("OrderSubmitted", 1)).apply(event("OrderAccepted", 2))


def test_the_table_has_every_step_of_the_issue() -> None:
    wanted = {
        "INITIALIZED": "DENIED SUBMITTED",
        "SUBMITTED": "ACCEPTED REJECTED UNKNOWN PARTIALLY_FILLED FILLED",
        "ACCEPTED": "PARTIALLY_FILLED FILLED CANCEL_PENDING CANCELED EXPIRED UNKNOWN",
        "PARTIALLY_FILLED": "PARTIALLY_FILLED FILLED CANCEL_PENDING CANCELED EXPIRED UNKNOWN",
        "CANCEL_PENDING": "CANCELED PARTIALLY_FILLED FILLED ACCEPTED UNKNOWN",
    }
    for before, after in wanted.items():
        assert {OrderState(s) for s in after.split()} <= TRANSITIONS[OrderState(before)]


def test_two_fills_give_the_exact_average_and_apply_returns_a_new_order() -> None:
    order = accepted()
    part = order.apply(fill(3, 40, "100.10"))
    done = part.apply(fill(4, 60, "100.20"))
    assert (order.state, order.filled_quantity) == (OrderState.ACCEPTED, 0)
    assert (part.state, part.remaining) == (OrderState.PARTIALLY_FILLED, 60)
    assert (done.state, done.filled_quantity) == (OrderState.FILLED, 100)
    assert done.average_price == Decimal("100.16")
    assert (done.charges, done.last_fill) == (Decimal("2.00"), 4)
    assert Order.from_events(done.events) == done


def test_an_average_does_not_drift_over_many_fills() -> None:
    order = create(3).apply(event("OrderSubmitted", 1))
    for number, price in enumerate(("0.10", "0.10", "0.11"), start=2):
        order = order.apply(fill(number, 1, price))
    assert order.average_price == Decimal("0.31") / 3


def test_a_repeated_event_changes_nothing() -> None:
    once = accepted().apply(fill(3, 40, "100"))
    assert once.apply(fill(3, 40, "100")) is once


def test_a_fill_above_the_open_quantity_is_refused() -> None:
    part = accepted().apply(fill(3, 40, "100"))
    done = part.apply(fill(4, 60, "100"))
    for order, quantity in ((part, 61), (done, 1)):
        with pytest.raises(OverfillError):
            order.apply(fill(9, quantity, "100"))
    assert (part.filled_quantity, len(part.events)) == (40, 4)


@pytest.mark.parametrize(
    "bad",
    [
        fill(9, 0, "100"),
        fill(9, -5, "100"),
        fill(9, 5, "0"),
        fill(9, 5, "NaN"),
        event("SharesSplit", 9),
        event("OrderCanceled", 9, order_id="another"),
    ],
)
def test_an_event_that_makes_no_sense_is_refused(bad: DomainEvent) -> None:
    with pytest.raises(ValueError, match="order"):
        accepted().apply(bad)


def test_a_refused_cancel_goes_back_to_where_the_order_was() -> None:
    order = accepted()
    for number, before in ((5, order), (7, order.apply(fill(3, 40, "100")))):
        pending = before.apply(event("OrderCancelRequested", number))
        assert pending.state is OrderState.CANCEL_PENDING
        assert pending.apply(event("OrderCancelRejected", number + 1)).state is before.state


@pytest.mark.parametrize(("quantity", "state"), [(40, "PARTIALLY_FILLED"), (100, "FILLED")])
def test_a_cancel_refused_after_a_fill_overtook_it_is_recorded(quantity: int, state: str) -> None:
    pending = accepted().apply(event("OrderCancelRequested", 3))
    filled = pending.apply(fill(4, quantity, "100"))
    refused = filled.apply(event("OrderCancelRejected", 5))
    assert (refused.state, refused.filled_quantity) == (OrderState(state), quantity)
    assert Order.from_events(refused.events) == refused
    with pytest.raises(IllegalTransition):  # one request gets one answer
        refused.apply(event("OrderCancelRejected", 6))


def test_a_late_acknowledgement_does_not_drop_a_pending_cancel() -> None:
    pending = accepted().apply(event("OrderCancelRequested", 3))
    with pytest.raises(IllegalTransition):
        pending.apply(event("OrderAccepted", 4))
    with pytest.raises(IllegalTransition):
        accepted().apply(event("OrderCancelRejected", 4))


def test_an_unknown_order_moves_only_through_reconciliation() -> None:
    lost = accepted().apply(fill(3, 40, "100")).apply(event("OrderUnknown", 4))
    for late in (event("OrderCanceled", 5), fill(6, 60, "100")):
        with pytest.raises(IllegalTransition):
            lost.apply(late)
    assert lost.apply(event("OrderCanceled", 5, reconciled=True)).state is OrderState.CANCELED
    assert lost.apply(fill(6, 60, "100", reconciled=True)).state is OrderState.FILLED
    found = lost.apply(event("OrderAccepted", 7, reconciled=True))
    assert found.state is OrderState.PARTIALLY_FILLED


def test_the_events_of_a_paper_account_rebuild_its_orders() -> None:
    provider = FrameProvider(frame({"A": [100, 100, 100, 94]}), 1)
    acc = PaperAccount(provider, clock=SessionClock(provider))
    market = acc.place_order(OrderTicket(symbol="A", side="BUY", quantity=10))
    stop = acc.place_order(
        OrderTicket(symbol="A", side="BUY", quantity=1, order_type="SL-M", trigger_price=100)
    )
    waiting = acc.place_order(
        OrderTicket(symbol="A", side="BUY", quantity=1, order_type="LIMIT", price=95)
    )
    denied = acc.place_order(
        OrderTicket(symbol="A", side="BUY", quantity=1, order_type="LIMIT", price=95.03)
    )
    provider.advance()
    acc.refresh()
    acc.cancel_order(waiting.id)
    events = acc.drain_events()
    for view in (market, stop, waiting, denied):
        own = [e for e in events if e.payload.get("order", {}).get("id") == view.id]
        assert Order.from_events(own) == acc._book.orders[view.id]


def test_a_paper_fill_adds_to_an_earlier_partial_fill() -> None:
    provider = FrameProvider(frame({"A": [100, 100]}), 1)
    acc = PaperAccount(provider, clock=SessionClock(provider), slippage_bps=0, costs="zerodha")
    placed = acc.place_order(OrderTicket(symbol="A", side="BUY", quantity=10))
    order = acc._book.orders[placed.id]
    order.fill(4, Decimal("90"), Decimal("0"), None)
    provider.advance()
    acc.refresh()
    assert (order.filled_quantity, order.average_price) == (10, Decimal("96"))


@pytest.mark.parametrize("state", [OrderState.SUBMITTED, OrderState.CANCEL_PENDING])
def test_the_account_keeps_an_order_that_may_still_fill(
    monkeypatch: pytest.MonkeyPatch, state: OrderState
) -> None:
    monkeypatch.setattr("harness.paper.KEEP_ORDERS", 1)
    provider = FrameProvider(frame({"A": [100, 100]}), 1)
    acc = PaperAccount(provider, clock=SessionClock(provider))
    first = acc.place_order(OrderTicket(symbol="A", side="BUY", quantity=1))
    acc._book.orders[first.id].state = state
    acc.place_order(OrderTicket(symbol="A", side="BUY", quantity=1))
    assert first.id in acc._book.orders


KINDS: tuple[EventType, ...] = (
    "OrderDenied",
    "OrderSubmitted",
    "OrderAccepted",
    "OrderTriggered",
    "OrderRejected",
    "OrderCancelRequested",
    "OrderCancelRejected",
    "OrderCanceled",
    "OrderExpired",
    "OrderUnknown",
)


class RandomEvents(RuleBasedStateMachine):
    """Any events in any order: each is applied, or refused without changing the order."""

    def __init__(self) -> None:
        super().__init__()
        self.order = create()
        self.number = 0
        self.filled = 0
        self.value = Decimal(0)

    def send(self, new: DomainEvent) -> bool:
        before = replace(self.order)
        try:
            after = self.order.apply(new)
        except IllegalTransition:
            assert self.order == before
            return False
        assert after.state is before.state or after.state in TRANSITIONS[before.state]
        self.order = after
        return True

    @rule(kind=st.sampled_from(KINDS), reconciled=st.booleans())
    def step(self, kind: EventType, reconciled: bool) -> None:
        self.number += 1
        self.send(event(kind, self.number, reconciled=reconciled))

    @rule(quantity=st.integers(1, 120), paise=st.integers(1, 10_000_000), ok=st.booleans())
    def fill(self, quantity: int, paise: int, ok: bool) -> None:
        self.number += 1
        price = Decimal(paise).scaleb(-2)
        if self.send(fill(self.number, quantity, str(price), reconciled=ok)):
            self.filled += quantity
            self.value += price * quantity

    @invariant()
    def filled_never_passes_the_quantity_and_never_falls(self) -> None:
        assert 0 <= self.order.filled_quantity == self.filled <= self.order.quantity
        assert (self.order.state is OrderState.FILLED) <= (self.order.remaining == 0)
        if self.filled:
            assert self.order.average_price is not None
            assert abs(self.order.average_price - self.value / self.filled) < Decimal("1e-15")

    @invariant()
    def its_events_rebuild_it(self) -> None:
        assert Order.from_events(self.order.events) == self.order


TestRandomEvents = RandomEvents.TestCase


def test_a_partly_filled_order_keeps_the_close_of_its_newest_fill() -> None:
    first, second = fill(3, 40, "100"), fill(4, 10, "100")
    first.payload["entry"]["session"] = "2025-01-07"
    second.payload["entry"]["session"] = "2025-01-08"
    part = accepted().apply(first)
    assert part.view().filled_at == datetime(2025, 1, 7, 10, tzinfo=UTC)
    assert part.apply(second).view().filled_at == datetime(2025, 1, 8, 10, tzinfo=UTC)
