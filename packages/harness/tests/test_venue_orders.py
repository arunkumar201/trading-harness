"""The paper account with its orders filled by an execution adapter, one report at a time."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from harness.domain import InstrumentId, Price, Quality, Quantity, Quote
from harness.execution import OrderExpired, OrderFilled, PaperExecution, VenueOrder
from harness.orders import OrderState, OrderTicket
from harness.paper import PaperAccount
from harness.risk.state import Actor, ActorKind
from harness.testing import FrameProvider, frame

FRIDAY = date(2024, 1, 5)
MONDAY = date(2024, 1, 8)
PERSON = Actor(ActorKind.PERSON, "me", admin=True, fresh_login=True)


class Desk:
    """An account, an adapter and a clock that a test moves by hand."""

    def __init__(self) -> None:
        self.now = datetime(2024, 1, 5, 4, 0, tzinfo=UTC)  # Friday, 09:30 in India
        closes = frame({"A": [100.0] * 5, "B": [50.0] * 5})
        self.provider = FrameProvider(closes, visible=4)  # up to Thursday
        self.account = PaperAccount(self.provider, clock=lambda: self.now)
        self.venue = PaperExecution(lambda: self.now, slippage_bps=0)
        self.number = 0
        self.see(100)

    def see(self, price: float, symbol: str = "A") -> None:
        self.account.use_trades(
            {**self.account._traded, symbol: Decimal(str(price))}, self.now.date()
        )

    def place(self, side: str = "BUY", quantity: int = 10, **more: Any) -> str:
        ticket = OrderTicket(symbol="A", side=side, quantity=quantity, **more)  # type: ignore[arg-type]
        view = self.account.place_order(ticket)
        if self.account.unproven:
            self.venue.submit(self.account._book.orders[view.id])
            self.account.accept_order(view.id)
        return view.id

    def trade(self, price: float, quantity: int | None = None) -> list[Any]:
        self.now += timedelta(seconds=2)
        self.number += 1
        self.see(price)
        quote = Quote(
            instrument_id=InstrumentId.of("A"),
            last=Price(str(price)),
            exchange_ts=self.now,
            received_ts=self.now,
            sequence=self.number,
            provider="test",
            quality=Quality.OK,
        )
        reports = self.venue.on_quote(quote, None if quantity is None else Quantity(quantity))
        for report in reports:
            self.account.book(report)
        return reports

    def state(self, order_id: str) -> OrderState:
        return self.account._book.orders[order_id].state


def kinds(account: PaperAccount) -> list[str]:
    return [e.type for e in account.drain_events()]


def test_an_order_is_submitted_accepted_and_filled_in_parts() -> None:
    desk = Desk()
    order_id = desk.place()
    desk.trade(101, 4)
    assert desk.state(order_id) is OrderState.PARTIALLY_FILLED
    desk.trade(102)
    assert desk.state(order_id) is OrderState.FILLED
    assert kinds(desk.account) == [
        "SessionStarted",
        "OrderSubmitted",
        "OrderAccepted",
        "OrderFilled",
        "OrderFilled",
    ]
    assert [e.fill.quantity for e in desk.account.ledger if e.fill] == [4, 6]
    assert desk.account.reconcile() == []
    position = desk.account.snapshot().positions[0]
    assert (position.quantity, position.last_price, position.sellable_quantity) == (10, 102.0, 0)


def test_a_repeated_report_changes_nothing() -> None:
    desk = Desk()
    desk.place(order_type="SL-M", trigger_price=101)
    reports = [*desk.trade(101), *desk.trade(103)]
    before = desk.account.to_state()
    assert [r.type for r in reports] == ["OrderTriggered", "OrderFilled"]
    for report in reports:
        desk.account.book(report)
    assert desk.account.to_state() == before


def test_a_fill_that_does_not_fit_stops_trading() -> None:
    desk = Desk()
    order_id = desk.place()
    skipped = OrderFilled(
        order_id=order_id,
        at=desk.now,
        fill_id=f"{order_id}:5",
        quantity=Quantity(5),
        price=Price("100"),
    )
    desk.account.book(skipped)
    assert desk.account.trading_state == "HALTED"
    assert desk.account.ledger == ()


def test_daily_closes_do_not_fill_these_orders_and_a_saved_account_remembers() -> None:
    desk = Desk()
    order_id = desk.place()
    desk.provider.advance()
    desk.now += timedelta(days=3)
    again = PaperAccount.from_state(desk.account.to_state(), desk.provider, clock=lambda: desk.now)
    again.refresh()
    assert again.trading_state == "ACTIVE"
    assert again._book.orders[order_id].state is OrderState.ACCEPTED
    # With no trade seen since the load there is no price to check an order against.
    assert again.place_order(OrderTicket(symbol="A", side="BUY", quantity=1)).status == "REJECTED"


def test_a_trade_on_the_next_day_settles_the_shares() -> None:
    desk = Desk()
    desk.place()
    desk.trade(100)
    desk.now = datetime(2024, 1, 8, 4, 0, tzinfo=UTC)
    desk.see(104)
    snapshot = desk.account.snapshot()
    assert snapshot.as_of == MONDAY
    assert snapshot.positions[0].sellable_quantity == 10
    desk.place("SELL")
    desk.trade(105)
    assert desk.account.snapshot().positions == []
    assert desk.account.reconcile() == []


def test_an_order_expires_at_the_close() -> None:
    desk = Desk()
    order_id = desk.place(order_type="LIMIT", price=95)
    desk.now = datetime(2024, 1, 5, 10, 0, tzinfo=UTC)
    for report in desk.venue.expire():
        assert isinstance(report, OrderExpired)
        desk.account.book(report)
    assert desk.state(order_id) is OrderState.EXPIRED


def test_an_order_on_its_way_is_cancelled_when_trading_stops() -> None:
    desk = Desk()
    view = desk.account.place_order(OrderTicket(symbol="A", side="BUY", quantity=1))
    assert desk.state(view.id) is OrderState.SUBMITTED
    desk.account.set_kill_switch(True)
    desk.account.accept_order(view.id)
    assert desk.state(view.id) is OrderState.CANCELED


def test_a_loss_on_a_traded_price_stops_trading() -> None:
    desk = Desk()
    desk.place(quantity=1900)
    desk.trade(100)
    desk.now = datetime(2024, 1, 8, 4, 0, tzinfo=UTC)
    desk.see(100)
    desk.account.snapshot()
    desk.trade(81)
    denied = desk.account.place_order(OrderTicket(symbol="A", side="BUY", quantity=1))
    assert denied.reason_code == "DAILY_LOSS"
    assert desk.account.trading_state == "HALTED"


# --- an order whose answer was lost ----------------------------------------------------------


def lost(desk: Desk) -> str:
    return desk.account.place_order(OrderTicket(symbol="A", side="BUY", quantity=10)).id


def test_an_order_the_venue_never_got_is_rejected_and_not_sent_again() -> None:
    desk = Desk()
    order_id = lost(desk)
    assert desk.venue.find(order_id) is None
    desk.account.drain_events()
    desk.account.settle(order_id, None)
    assert desk.state(order_id) is OrderState.REJECTED
    assert kinds(desk.account) == ["OrderUnknown", "OrderRejected"]
    assert desk.account.unproven == [] and desk.account.trading_state == "ACTIVE"


@pytest.mark.parametrize("done", [OrderState.PARTIALLY_FILLED, OrderState.CANCELED])
def test_an_order_the_venue_filled_gets_its_fills_once(done: OrderState) -> None:
    desk = Desk()
    order_id = lost(desk)
    desk.venue.submit(desk.account._book.orders[order_id])
    desk.now += timedelta(seconds=1)
    quote = Quote(
        instrument_id=InstrumentId.of("A"),
        last=Price("100"),
        exchange_ts=desk.now,
        received_ts=desk.now,
        sequence=1,
        provider="test",
        quality=Quality.OK,
    )
    desk.venue.on_quote(quote, Quantity(4))
    if done is OrderState.CANCELED:
        desk.venue.cancel(order_id)
    record = desk.venue.find(order_id)
    assert record is not None and record.state is done
    for _ in range(2):
        desk.account.settle(order_id, record)
    assert desk.state(order_id) is done
    assert desk.account.snapshot().positions[0].quantity == 4
    assert desk.account.reconcile() == []


def test_the_venue_remembers_how_each_order_ended() -> None:
    desk = Desk()
    order_id = desk.place()
    desk.trade(100)
    assert desk.venue.find(order_id) == VenueOrder(
        state=OrderState.FILLED,
        fills=(
            OrderFilled(
                order_id=order_id,
                at=desk.now,
                fill_id=f"{order_id}:0",
                quantity=Quantity(10),
                price=Price("100"),
            ),
        ),
    )


def test_an_old_price_cannot_fill_an_order_after_a_restart() -> None:
    desk = Desk()
    desk.now += timedelta(minutes=5)
    order_id = desk.place()
    placed, desk.now = desk.now, desk.now - timedelta(minutes=5)  # the clock starts behind
    desk.venue = PaperExecution(lambda: desk.now, slippage_bps=0)
    desk.venue.submit(desk.account._book.orders[order_id])
    assert desk.trade(100) == []
    desk.now = placed
    assert [r.type for r in desk.trade(100)] == ["OrderFilled"]
