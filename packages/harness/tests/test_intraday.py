"""Waiting orders that fill at single trades while a session is open, or in a practice session."""

from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast

import pandas as pd
import pytest
from harness.calendar import IST
from harness.domain import ChargeBreakdown, InstrumentId
from harness.exchange import ExchangeRules
from harness.intraday import OpenSession, Trade
from harness.market import ShareAction
from harness.orders import Order, OrderTicket, OrderView, Side
from harness.paper import PaperAccount
from harness.risk import InstrumentRule, ReasonCode, RiskLimits
from harness.risk.state import Actor, ActorKind
from harness.testing import FrameProvider, frame
from harness.tools import ToolError

MON, TUE, WED = date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23)
SAT = date(2026, 12, 19)
FRI = date(2026, 12, 18)
PERSON = Actor(ActorKind.PERSON, "arun", admin=True, fresh_login=True)


class Rules:
    """An exchange that is open on weekdays and takes no charges."""

    def __init__(self) -> None:
        self.calendar = self
        self.charges = SimpleNamespace(charges=lambda trade: ChargeBreakdown())

    def session(self, day: date) -> Any:
        if day.weekday() >= 5:
            return None
        return SimpleNamespace(close=datetime.combine(day, time(15, 30), IST))

    def add_sessions(self, day: date, count: int) -> date:
        return cast(date, (pd.Timestamp(day) + pd.offsets.BDay(count)).date())

    def instrument(self, symbol: str) -> InstrumentId:
        return InstrumentId.of(symbol)

    def shut(self, day: date) -> str | None:
        return "The market is shut." if day.weekday() >= 5 else None

    def rule(self, symbol: str, day: date) -> InstrumentRule:
        return InstrumentRule()


class SamplePrices(FrameProvider):
    synthetic = True


class Desk:
    """An account with sample prices from Friday 18 to Wednesday 23 December, and its clock."""

    def __init__(self, *, limits: RiskLimits | None = None, sample: bool = True) -> None:
        closes = frame({"A": [100, 101, 102, 103], "B": [50, 50, 50, 50]}, start="2026-12-18")
        self.prices = (SamplePrices if sample else FrameProvider)(closes, 1)
        self.now = datetime.min
        self.at(FRI, 18)
        self.account = PaperAccount(
            self.prices,
            limits=limits,
            clock=lambda: self.now,
            rules=cast(ExchangeRules, Rules()),
        )

    def at(self, day: date, hour: int, *, closes: int | None = None) -> None:
        self.now = datetime.combine(day, time(hour), IST)
        self.prices.visible = closes or self.prices.visible

    def practise(self, day: date) -> None:
        self.account.offer(OpenSession(day, practice=True))

    def open(self, day: date) -> None:
        self.account.offer(OpenSession(day))

    def place(self, side: Side = "BUY", quantity: int = 10, **fields: Any) -> OrderView:
        self.now += timedelta(seconds=2)  # below the limit on orders a second
        given = {"symbol": "A", "side": side, "quantity": quantity} | fields
        return self.account.place_order(OrderTicket.model_validate(given))

    def trade(self, price: float, symbol: str = "A", *, seconds: float = 2) -> None:
        self.now += timedelta(seconds=seconds)
        self.account.match({symbol: Trade(Decimal(str(price)), self.now)})

    def order(self, placed: OrderView) -> OrderView:
        return next(o for o in self.account.snapshot().orders if o.id == placed.id)

    def reload(self) -> None:
        saved = json.loads(json.dumps(self.account.to_state()))
        rules = cast(ExchangeRules, Rules())
        again = PaperAccount.from_state(saved, self.prices, clock=lambda: self.now, rules=rules)
        assert again.to_state() == saved
        assert again.trading_state == self.account.trading_state
        self.account = again


def test_a_market_order_fills_at_the_next_trade_of_a_practice_session() -> None:
    desk = Desk()
    desk.practise(FRI)
    assert desk.account.snapshot().fills_in == "PRACTICE"
    placed = desk.place()
    assert (placed.status, placed.fills_in, placed.fills_on) == ("OPEN", "PRACTICE", FRI)

    # A trade from before the order, or from the same moment, is a price that was known.
    for age in (0, 5):
        desk.account.match({"A": Trade(Decimal(90), placed.placed_at - timedelta(seconds=age))})
    assert desk.order(placed).status == "OPEN"

    desk.trade(100.5)
    done = desk.order(placed)
    assert (done.status, done.average_price) == ("COMPLETE", Decimal("100.60"))  # with slippage
    assert (done.fills_in, done.fills_on, done.synthetic) == ("PRACTICE", FRI, True)
    assert done.filled_at == desk.now
    account = desk.account.snapshot()
    assert account.positions[0].last_price == Decimal("100.50")
    assert account.cash == account.starting_cash - 1006
    assert desk.account.reconcile() == []
    desk.reload()
    assert desk.order(placed) == done


def test_shares_bought_in_a_practice_session_are_sold_the_next_day() -> None:
    desk = Desk()
    desk.practise(FRI)
    desk.place()
    desk.trade(100)
    assert desk.place("SELL").reason_code == "NOT_SELLABLE"
    # On Saturday the practice session is still Friday's, so the sale waits for Monday.
    desk.at(SAT, 12)
    waiting = desk.place("SELL")
    assert (waiting.status, waiting.fills_in, waiting.fills_on) == ("OPEN", "CLOSE", MON)
    desk.trade(100)
    assert desk.order(waiting).status == "OPEN"
    desk.at(MON, 11)
    desk.open(MON)
    desk.trade(100.2)
    done = desk.order(waiting)
    assert (done.status, done.fills_in, done.fills_on) == ("COMPLETE", "DAY", MON)
    assert desk.account.reconcile() == []


def test_a_day_with_fills_is_booked_on_that_day_and_goes_on_at_its_close() -> None:
    desk = Desk()
    desk.at(MON, 11)
    desk.open(MON)
    bought = desk.place()
    assert (bought.fills_in, bought.fills_on) == ("DAY", MON)
    lower = desk.place(order_type="LIMIT", price=95)
    desk.trade(100)
    assert (desk.order(bought).status, desk.order(lower).status) == ("COMPLETE", "OPEN")
    (held,) = desk.account.snapshot().positions
    assert (held.quantity, held.sellable_quantity) == (10, 0)
    assert desk.place("SELL").reason_code == "NOT_SELLABLE"
    assert desk.account.snapshot().as_of == FRI  # Monday's close isn't known
    desk.reload()

    desk.at(MON, 16, closes=2)
    after = desk.account.snapshot()
    assert (after.as_of, after.positions[0].last_price) == (MON, 101)
    assert after.positions[0].sellable_quantity == 0
    assert "2026-12-21" in (desk.order(lower).reason or "")
    assert desk.account.reconcile() == []
    desk.reload()

    desk.at(TUE, 11)
    desk.open(TUE)
    sold = desk.place("SELL")
    desk.trade(102)
    assert desk.order(sold).status == "COMPLETE"
    assert desk.account.reconcile() == []


def test_an_order_that_no_trade_fills_is_tried_at_the_close() -> None:
    desk = Desk()
    desk.practise(FRI)
    placed = desk.place()
    desk.account.offer(None)  # the feed stopped
    desk.trade(100)
    assert desk.order(placed).status == "OPEN"
    desk.at(MON, 16, closes=2)
    done = desk.order(placed)
    assert (done.status, done.fills_in, done.fills_on) == ("COMPLETE", "CLOSE", MON)
    assert done.average_price == Decimal("101.10")


def test_prices_that_an_order_does_not_take_change_nothing() -> None:
    desk = Desk()
    desk.practise(FRI)
    limit = desk.place(order_type="LIMIT", price=99)
    stop = desk.place(order_type="SL", price=103, trigger_price=102)
    before = desk.account.to_state()
    desk.trade(100)
    assert desk.account.to_state() == before
    desk.trade(103.5)  # past the trigger, and over the limit
    assert desk.order(stop).status == "OPEN"
    desk.trade(101)  # triggered before, so it no longer has to be past the trigger
    assert desk.order(stop).average_price == 101
    desk.trade(98.5)
    assert desk.order(limit).average_price == Decimal("98.50")


def test_a_practice_order_can_be_placed_on_a_weekend() -> None:
    desk = Desk()
    desk.at(SAT, 12)
    assert desk.place().reason_code == "NO_SESSION"
    desk.practise(FRI)
    placed = desk.place()
    assert placed.status == "OPEN"
    desk.trade(100)
    assert desk.order(placed).fills_on == FRI


def test_real_prices_have_no_practice_session() -> None:
    desk = Desk(sample=False)
    with pytest.raises(ValueError, match="sample"):
        desk.practise(FRI)


# --- limits -------------------------------------------------------------------------------------


def test_the_kill_switch_stops_fills() -> None:
    desk = Desk()
    desk.practise(FRI)
    placed = desk.place()
    desk.account.set_kill_switch(True, "Lunch")
    desk.trade(100)
    assert desk.order(placed).status == "CANCELLED"
    assert desk.place().reason_code == "TRADING_HALTED"
    assert desk.account.snapshot().positions == []


def test_limits_are_checked_again_at_the_fill() -> None:
    desk = Desk(limits=RiskLimits(max_order_value=1_010))
    desk.practise(FRI)
    placed = desk.place()
    desk.trade(105)  # 1,050 for ten shares
    refused = desk.order(placed)
    assert (refused.status, refused.reason_code) == ("CANCELLED", "MAX_ORDER_VALUE")
    assert desk.account.snapshot().positions == []


def test_a_loss_during_the_day_stops_the_orders_that_were_due() -> None:
    desk = Desk(limits=RiskLimits(max_daily_loss=100))
    desk.practise(FRI)
    desk.place(quantity=50)
    desk.trade(100)
    desk.at(MON, 10)
    desk.open(MON)
    waiting = desk.place(quantity=1)
    desk.trade(97)  # 150 lost on the 50 shares held
    account = desk.account.snapshot()
    assert account.trading_state == "HALTED"
    assert desk.order(waiting).status == "CANCELLED"
    # The day's loss is counted from its start, also after its close.
    desk.at(MON, 16, closes=2)
    desk.account.refresh()
    assert desk.account._book.day_start_equity > account.equity


def test_no_fill_past_the_circuit_limit() -> None:
    desk = Desk(limits=RiskLimits(price_collar_pct=50))
    desk.practise(FRI)
    placed = desk.place()
    desk.trade(120)  # the upper limit of 20%: nobody sells there
    assert desk.order(placed).status == "OPEN"


def test_the_events_give_the_same_order() -> None:
    desk = Desk()
    desk.practise(FRI)
    placed = desk.place()
    desk.trade(100)
    events = [e for e in desk.account.drain_events() if "order" in e.payload]
    rebuilt = Order.from_events(events)
    assert rebuilt.view(synthetic=True) == desk.order(placed)
    assert rebuilt == desk.account._book.orders[placed.id]


def test_a_price_known_before_the_change_never_fills_it() -> None:
    desk = Desk()
    desk.practise(FRI)
    placed = desk.place(order_type="LIMIT", price=95)
    seen = desk.now + timedelta(seconds=1)
    desk.now += timedelta(seconds=2)
    assert desk.account.modify_order(placed.id, price=Decimal(101)).refused is None
    desk.account.match({"A": Trade(Decimal(100), seen)})
    assert desk.order(placed).status == "OPEN"
    desk.trade(100)
    done = desk.order(placed)
    assert (done.status, done.average_price) == ("COMPLETE", 100)
    events = [e for e in desk.account.drain_events() if "order" in e.payload]
    assert [e.type for e in events] == ["OrderAccepted", "OrderModified", "OrderFilled"]
    assert Order.from_events(events) == desk.account._book.orders[placed.id]


def test_a_change_late_in_the_day_is_for_the_next_session() -> None:
    desk = Desk()
    desk.at(MON, 10)
    placed = desk.place(order_type="LIMIT", price=95)
    assert placed.fills_on == MON
    desk.at(MON, 15)
    changed = desk.account.modify_order(placed.id, price=Decimal(105)).order
    assert changed.fills_on == TUE
    desk.at(MON, 18, closes=2)
    assert desk.order(placed).status == "OPEN"
    desk.at(TUE, 18, closes=3)
    assert desk.order(placed).fills_on == TUE
    assert desk.order(placed).status == "COMPLETE"


def test_the_same_stock_can_be_bought_on_the_day_of_a_reset() -> None:
    desk = Desk()
    desk.practise(FRI)
    desk.place()
    desk.trade(100)
    desk.account.reset(Decimal(50_000), operator="arun", reason="Start again")
    desk.place(quantity=4)
    desk.trade(100)
    (held,) = desk.account.snapshot().positions
    assert (held.quantity, held.sellable_quantity) == (4, 0)
    assert desk.account.reconcile() == []
    desk.reload()
    desk.at(MON, 18, closes=2)
    desk.practise(TUE)
    assert desk.account.snapshot().positions[0].sellable_quantity == 4
    assert desk.account.reconcile() == []


def test_a_reset_keeps_a_split_that_was_already_made() -> None:
    prices = FrameProvider(frame({"A": [100, 50, 50]}, start="2026-12-18"), 1)
    prices.actions = [ShareAction(symbol="A", ex_date=MON, ratio=2.0)]
    desk = Desk()
    desk.prices = prices
    desk.account = PaperAccount(prices, clock=lambda: desk.now, rules=desk.account._rules)
    desk.place()
    desk.at(MON, 9)
    desk.account.snapshot()
    desk.account.reset(Decimal(100_000), operator="arun", reason="Start again")
    desk.at(MON, 18, closes=2)
    desk.place()
    assert desk.account.reconcile() == []


def test_changing_an_order_is_as_rate_limited_as_placing_one() -> None:
    desk = Desk()
    desk.practise(FRI)
    waiting = desk.place(order_type="LIMIT", price=Decimal(90))
    desk.now += timedelta(seconds=2)
    refused = [desk.account.modify_order(waiting.id, quantity=11 + n).refused for n in range(20)]
    assert any(one is not None and one.code == ReasonCode.ORDER_RATE for one in refused)
    desk.now += timedelta(seconds=2)
    assert desk.account.modify_order(waiting.id, quantity=5).refused is None


def test_a_reset_does_not_give_back_the_day_of_losses() -> None:
    desk = Desk(limits=RiskLimits(max_daily_loss=100))
    desk.practise(FRI)
    desk.place(quantity=50)
    desk.trade(100)
    desk.at(MON, 10)
    desk.open(MON)
    desk.place(quantity=1)
    desk.trade(97)  # 150 lost on the 50 shares held
    assert desk.account.snapshot().trading_state == "HALTED"
    desk.account.reset(Decimal(1_000_000), operator="Arun", reason="start again")
    result = desk.account.day_result()
    assert result.loss >= result.limit
    with pytest.raises(ToolError, match="next session"):
        desk.account.set_kill_switch(False, "go on", actor=PERSON)
