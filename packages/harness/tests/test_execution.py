"""The paper execution adapter: orders fill from later trades only, and never better than asked."""

from __future__ import annotations

import inspect
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import count
from typing import Any

import harness.execution.paper
import pytest
from harness.calendar import IST
from harness.domain import InstrumentId, Price, Quality, Quantity, Quote
from harness.events import DomainEvent
from harness.execution import (
    ExecutionAdapter,
    ExecutionEvent,
    OrderExpired,
    OrderFilled,
    OrderTriggered,
    PaperExecution,
)
from harness.ledger import fill_id
from harness.orders import Order, OrderState, OrderTicket
from harness.sample import read_trades
from hypothesis import given
from hypothesis import strategies as st

TEN = datetime(2026, 12, 21, 10, tzinfo=IST)  # a Monday
CLOSE = datetime(2026, 12, 21, 15, 30, tzinfo=IST)


class Venue:
    """An adapter whose clock the test moves, one second for each trade."""

    def __init__(self, start: datetime = TEN, **settings: Any) -> None:
        self.now = start
        self.numbers = count(1)
        self.adapter = PaperExecution(lambda: self.now, **settings)

    def submit(self, order_id: str = "o1", side: str = "BUY", quantity: int = 100, **k: Any) -> str:
        self.adapter.submit(make(order_id, side, quantity, self.now, **k))
        return order_id

    def trade(
        self, price: str, quantity: int | None = None, symbol: str = "A", **changes: Any
    ) -> list[ExecutionEvent]:
        self.now += timedelta(seconds=1)
        quote = Quote(
            instrument_id=InstrumentId.of(symbol),
            last=Price(price),
            exchange_ts=self.now,
            received_ts=self.now,
            sequence=next(self.numbers),
            provider="test",
            quality=Quality.OK,
        ).model_copy(update=changes)
        return self.adapter.on_quote(quote, None if quantity is None else Quantity(quantity))


def make(order_id: str, side: str, quantity: int, placed_at: datetime, **kwargs: Any) -> Order:
    return Order.create(
        OrderTicket(symbol="A", side=side, quantity=quantity, **kwargs),
        order_id=order_id,
        account_id="a",
        event_id=f"{order_id}-0",
        sequence=1,
        at=placed_at,
        limits_version=1,
        last_price=Decimal("100"),
    )


def told(events: list[ExecutionEvent]) -> list[str]:
    """Each fill as shares@price, and other events by name."""
    return [
        f"{e.quantity}@{e.price.normalize():f}" if isinstance(e, OrderFilled) else e.type
        for e in events
    ]


# --- prices, by order type ------------------------------------------------------------------------


LIMIT = {"order_type": "LIMIT", "price": 100}
STOP = {"order_type": "SL-M", "trigger_price": 100}
T, X = "OrderTriggered", "OrderExpired"


@pytest.mark.parametrize(
    ("side", "order", "trades", "expected"),
    [
        # 5 basis points of 100 is 0.05, and 100.10 with slippage lies between two ticks.
        ("BUY", {}, ["100"], [["100@100.05"]]),
        ("SELL", {}, ["100"], [["100@99.95"]]),
        ("BUY", {}, ["100.10"], [["100@100.2"]]),
        ("SELL", {}, ["100.10"], [["100@100"]]),
        ("SELL", {}, ["0.05"], [["100@0.01"]]),
        ("BUY", LIMIT, ["100.05", "100"], [[], ["100@100"]]),
        ("BUY", LIMIT, ["99.50"], [["100@99.5"]]),
        ("SELL", LIMIT, ["99.95", "100"], [[], ["100@100"]]),
        ("SELL", LIMIT, ["100.50"], [["100@100.5"]]),
        # The trade that triggers a stop order is already done, so a later one fills it.
        ("BUY", STOP, ["99.95", "100", "110"], [[], [T], ["100@110.1"]]),
        ("SELL", STOP, ["100.05", "100", "90"], [[], [T], ["100@89.95"]]),
        # Once triggered, it stays a limit order when the price goes back over the trigger.
        (
            "BUY",
            {"order_type": "SL", "trigger_price": 100, "price": 101},
            ["99", "100", "101.05", "99"],
            [[], [T], [], ["100@99"]],
        ),
        (
            "SELL",
            {"order_type": "SL", "trigger_price": 100, "price": 99},
            ["101", "100", "98.95", "101"],
            [[], [T], [], ["100@101"]],
        ),
    ],
)
def test_fill_prices(
    side: str, order: dict[str, Any], trades: list[str], expected: list[list[str]]
) -> None:
    venue = Venue()
    venue.submit(side=side, **order)
    assert [told(venue.trade(price)) for price in trades] == expected


def test_slippage_and_tick_are_settings() -> None:
    venue = Venue(slippage_bps=100, tick=lambda symbol: Decimal("0.5"))
    venue.submit()
    assert told(venue.trade("100.10")) == ["100@101.5"]
    with pytest.raises(ValueError, match="slippage_bps"):
        Venue(slippage_bps=-1)


TICKS = st.integers(1900, 2100).map(lambda n: Decimal(n) * Decimal("0.05"))


@given(
    st.sampled_from(["BUY", "SELL"]),
    TICKS,
    st.none() | TICKS,
    st.lists(st.tuples(TICKS, st.none() | st.integers(0, 60)), max_size=30),
)
def test_no_limit_order_fills_at_a_worse_price_than_its_limit(
    side: str,
    limit: Decimal,
    trigger: Decimal | None,
    trades: list[tuple[Decimal, int | None]],
) -> None:
    kwargs: dict[str, Any] = {"order_type": "LIMIT", "price": float(limit)}
    if trigger is not None:
        # A stop order's limit is on the far side of its trigger, or the ticket is refused.
        limit, trigger = sorted((limit, trigger), reverse=side == "BUY")
        kwargs = {"order_type": "SL", "price": float(limit), "trigger_price": float(trigger)}
    venue = Venue()
    venue.submit(side=side, **kwargs)
    filled = 0
    for price, quantity in trades:
        for event in venue.trade(str(price), quantity):
            if isinstance(event, OrderFilled):
                assert event.price <= limit if side == "BUY" else event.price >= limit
                assert quantity is None or event.quantity <= quantity
                filled += event.quantity
    assert filled <= 100


# --- partial fills --------------------------------------------------------------------------------


def test_an_order_fills_in_parts_that_the_order_core_accepts() -> None:
    venue = Venue(slippage_bps=0)
    order = make("o1", "BUY", 100, TEN)
    venue.adapter.submit(order)
    reports = [e for q in (30, 0, 50, 90) for e in venue.trade("100", q)]
    assert told(reports) == ["30@100", "50@100", "20@100"]
    order.move(OrderState.ACCEPTED)
    ids = []
    for number, report in enumerate(reports, 1):
        assert isinstance(report, OrderFilled)
        assert report.fill_id == fill_id(order.id, order.filled_quantity)
        ids.append(report.fill_id)
        done = report.model_dump(mode="json") | {"charges": "0"}
        order = order.apply(
            DomainEvent(
                id=f"e{number}",
                sequence=number,
                type=report.type,
                at=report.at,
                account_id="a",
                payload={"order_id": order.id, "entry": {"sequence": number, "fill": done}},
            )
        )
    assert (order.state, len(set(ids))) == (OrderState.FILLED, 3)
    assert venue.trade("100", 90) == []


def test_orders_share_the_quantity_of_one_trade_in_the_order_they_came() -> None:
    venue = Venue()
    venue.submit("first", quantity=60, **LIMIT)
    venue.submit("second", quantity=60, **LIMIT)
    events = venue.trade("100", 100)
    assert [(e.order_id, *told([e])) for e in events] == [("first", "60@100"), ("second", "40@100")]


def test_a_restarted_adapter_goes_on_from_the_filled_quantity() -> None:
    order = make("o1", "SELL", 100, TEN, **STOP)
    order.move(OrderState.ACCEPTED)
    order.triggered = True
    order.fill(30, Decimal("99"), Decimal("0"), None)
    venue = Venue(TEN + timedelta(hours=1), slippage_bps=0)
    venue.adapter.submit(order)
    (event,) = venue.trade("105")
    assert isinstance(event, OrderFilled)
    assert (event.quantity, event.fill_id) == (70, fill_id("o1", 30))


# --- which trades count ---------------------------------------------------------------------------


@pytest.mark.parametrize("field", ["exchange_ts", "received_ts"])
def test_a_trade_known_when_the_order_was_accepted_never_fills_it(field: str) -> None:
    venue = Venue()
    venue.submit()
    assert venue.trade("100", **{field: TEN}) == []
    assert told(venue.trade("100", **{field: TEN + timedelta(milliseconds=1)})) == ["100@100.05"]


@pytest.mark.parametrize("quality", [Quality.STALE, Quality.SUSPECT])
def test_a_price_that_cannot_be_trusted_fills_and_triggers_nothing(quality: Quality) -> None:
    venue = Venue()
    venue.submit("market")
    venue.submit("stop", **STOP)
    assert venue.trade("100", quality=quality) == []
    assert told(venue.trade("100")) == ["100@100.05", T]


def test_a_repeated_or_late_trade_is_ignored() -> None:
    venue = Venue()
    venue.submit()
    at = TEN + timedelta(seconds=1)
    first = {"exchange_ts": at, "sequence": 7}
    assert told(venue.trade("100", 10, **first)) == ["10@100.05"]
    assert venue.trade("100", 10, **first) == []
    assert venue.trade("90", 10, exchange_ts=at, sequence=6) == []
    # Exchange times are in whole seconds, so the next trade can carry the same one.
    assert told(venue.trade("100", 10, exchange_ts=at, sequence=8)) == ["10@100.05"]


def test_only_trades_of_the_same_stock_on_the_nse_fill_an_order() -> None:
    venue = Venue()
    venue.submit()
    assert venue.trade("100", symbol="B") == []
    assert venue.trade("100", instrument_id=InstrumentId("BSE:A")) == []
    assert told(venue.trade("100")) == ["100@100.05"]


# --- submit, cancel and expiry --------------------------------------------------------------------


def test_submitting_twice_fills_once() -> None:
    venue = Venue()
    venue.submit()
    venue.submit()
    assert told(venue.trade("100")) == ["100@100.05"]
    venue.submit()
    assert venue.trade("100") == []


@pytest.mark.parametrize(
    "state", [OrderState.DENIED, OrderState.UNKNOWN, OrderState.FILLED, OrderState.CANCEL_PENDING]
)
def test_an_order_that_must_not_be_sent_is_refused(state: OrderState) -> None:
    order = make("o1", "BUY", 1, TEN)
    order.state = state
    with pytest.raises(ValueError, match="can't be submitted"):
        Venue().adapter.submit(order)


def test_a_cancelled_order_never_fills() -> None:
    venue = Venue()
    venue.submit()
    assert told(venue.trade("100", 10)) == ["10@100.05"]
    venue.adapter.cancel("o1")
    assert venue.trade("100") == []
    with pytest.raises(LookupError):
        venue.adapter.cancel("o1")


def test_a_day_order_expires_at_the_close() -> None:
    venue = Venue(CLOSE - timedelta(seconds=2))
    venue.submit("partly")
    venue.submit("waiting", **LIMIT)
    assert told(venue.trade("101", 10)) == ["10@101.1"]
    # The last trade of the day arrives after the close. It still counts, then the day is over.
    venue.now = CLOSE + timedelta(seconds=1)
    last = CLOSE - timedelta(milliseconds=1)
    assert told(venue.trade("101", 10, exchange_ts=last)) == ["10@101.1", X, X]
    assert venue.adapter.expire() == []


def test_orders_expire_without_a_trade_and_never_fill_at_or_after_the_close() -> None:
    venue = Venue(CLOSE - timedelta(seconds=1))
    venue.submit()
    assert venue.adapter.expire() == []
    assert venue.trade("100") == [OrderExpired(order_id="o1", at=CLOSE)]


@pytest.mark.parametrize(
    ("placed", "opens"),
    [
        ("2026-12-21T08:00", "2026-12-21T09:15"),
        ("2026-12-21T15:30", "2026-12-22T09:15"),
        ("2026-12-24T18:00", "2026-12-28T09:15"),  # Christmas, then a weekend
    ],
)
def test_an_order_placed_when_the_market_is_shut_is_for_the_next_session(
    placed: str, opens: str
) -> None:
    venue = Venue(datetime.fromisoformat(placed).replace(tzinfo=IST))
    venue.submit()
    assert venue.trade("100") == []
    opening = datetime.fromisoformat(opens).replace(tzinfo=IST)
    venue.now = opening - timedelta(seconds=2)
    assert venue.trade("100") == []
    assert told(venue.trade("100")) == ["100@100.05"]


# --- the recorded day -----------------------------------------------------------------------------


def replay() -> tuple[bytes, list[ExecutionEvent]]:
    """Play the day through a new adapter, with orders of each type for each stock."""
    now = datetime(2026, 12, 21, 3, tzinfo=UTC)
    adapter: ExecutionAdapter = PaperExecution(lambda: now)
    numbers, events = count(1), []
    for n, trade in enumerate(read_trades()):
        quote = trade.quote
        now = max(now, quote.received_ts)
        events += adapter.on_quote(quote, trade.quantity)
        if n % 500 == 0:
            low, high = (round(float(quote.last) * f, 1) for f in (0.995, 1.005))
            for side, near, far in (("BUY", high, low), ("SELL", low, high)):
                for kwargs in (
                    {},
                    {"order_type": "LIMIT", "price": far},
                    {"order_type": "SL", "trigger_price": near, "price": near},
                    {"order_type": "SL-M", "trigger_price": near},
                ):
                    order = make(f"o{next(numbers)}", side, 2000, now, **kwargs)
                    order.symbol = quote.instrument_id.symbol
                    adapter.submit(order)
    now = CLOSE.astimezone(UTC)
    assert isinstance(adapter, PaperExecution)
    events += adapter.expire()
    return "\n".join(e.model_dump_json() for e in events).encode(), events


def test_two_replays_of_the_recorded_day_are_byte_identical() -> None:
    first, events = replay()
    assert first == replay()[0]
    assert {type(e) for e in events} == {OrderTriggered, OrderFilled, OrderExpired}
    fills = [e for e in events if isinstance(e, OrderFilled)]
    assert len({e.fill_id for e in fills}) == len(fills)
    assert len({e.order_id for e in fills}) < len(fills)  # some orders filled in parts


def test_no_way_to_a_real_broker_or_the_wall_clock() -> None:
    source = inspect.getsource(harness.execution.paper)
    for word in ("oq_broker", "httpx", "requests", "socket", "urllib", "websocket"):
        assert f"import {word}" not in source
    assert "datetime.now" not in source
