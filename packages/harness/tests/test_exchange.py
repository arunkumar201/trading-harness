"""How the exchange's rules for a stock join the account's own limits."""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast

import pandas as pd
import pytest
from harness.calendar import IST
from harness.domain import ChargeBreakdown, InstrumentId, Price, Quantity
from harness.exchange import ExchangeRules, with_rule
from harness.execution import OrderFilled
from harness.ledger import fill_id
from harness.orders import OrderTicket, OrderView, Side
from harness.paper import PaperAccount
from harness.risk import InstrumentRule, RiskLimits
from harness.testing import FrameProvider, frame


@pytest.mark.parametrize(
    ("own", "exchange", "band"),
    [(20, 5, "0.05"), (5, 20, "0.05"), (20, None, "0.2")],
)
def test_the_narrower_band_counts(own: float, exchange: float | None, band: str) -> None:
    limits = RiskLimits(circuit_band_pct=own)
    joined = with_rule(limits, "A", InstrumentRule(circuit_band_pct=exchange))
    assert joined.band("A") == Decimal(band)
    assert joined.band("B") == limits.band("B")


def test_the_exchange_s_list_never_loosens_a_rule_that_a_person_set() -> None:
    own = InstrumentRule(tradable=False, lot_size=10, circuit_band_pct=2)
    limits = RiskLimits(instrument_rules={"A": own})
    joined = with_rule(limits, "A", InstrumentRule(tick_size=0.01, circuit_band_pct=20)).rule("A")
    assert (joined.tradable, joined.lot_size, joined.circuit_band_pct) == (False, 10, 2)
    assert joined.tick_size == Decimal("0.01")
    assert limits.rule("A") == own


# --- shares settle on the next trading day (T+1) ------------------------------------------------

MON, TUE, WED = date(2026, 12, 21), date(2026, 12, 22), date(2026, 12, 23)


class WeekdayRules:
    """An exchange with the usual hours on every weekday, and no charges."""

    @property
    def calendar(self) -> WeekdayRules:
        return self

    @property
    def charges(self) -> Any:
        return SimpleNamespace(charges=lambda trade: ChargeBreakdown())

    def session(self, day: date) -> Any:
        return SimpleNamespace(close=datetime.combine(day, time(15, 30), IST))

    def add_sessions(self, day: date, count: int) -> date:
        return (pd.Timestamp(day) + pd.offsets.BDay(count)).date()  # type: ignore[no-any-return]

    def covers(self, day: date) -> bool:
        return True

    def instrument(self, symbol: str) -> InstrumentId:
        return InstrumentId.of(symbol)

    def shut(self, day: date) -> str | None:
        return None

    def rule(self, symbol: str, day: date) -> InstrumentRule:
        return InstrumentRule()


class Days:
    """An account that bought 10 shares at Monday's close."""

    def __init__(self, tuesday: float = 105) -> None:
        closes = frame({"A": [99, 100, tuesday, 106]}, start="2026-12-18")
        self.prices = FrameProvider(closes, 1)
        self.at(MON, 10)
        self.account = PaperAccount(
            self.prices, clock=lambda: self.now, rules=cast(ExchangeRules, WeekdayRules())
        )
        self.place("BUY")
        self.at(MON, 16, closes=2)
        assert self.account.snapshot().orders[0].average_price == Decimal("100.05")

    def at(self, day: date, hour: int, *, closes: int | None = None) -> None:
        self.now = datetime.combine(day, time(hour), IST)
        self.prices.visible = closes or self.prices.visible

    def place(self, side: Side, **fields: Any) -> OrderView:
        given = {"symbol": "A", "side": side, "quantity": 10} | fields
        return self.account.place_order(OrderTicket.model_validate(given))


@pytest.mark.parametrize(
    ("fields", "close", "price"),
    [({}, 105, "104.90"), ({"order_type": "SL-M", "trigger_price": 98}, 97, "96.95")],
)
def test_shares_bought_yesterday_can_be_sold_before_today_s_close(
    fields: dict[str, Any], close: float, price: str
) -> None:
    days = Days(close)
    days.at(TUE, 11)
    assert days.account.snapshot().positions[0].sellable_quantity == 10
    ticket = OrderTicket.model_validate({"symbol": "A", "side": "SELL", "quantity": 10} | fields)
    assert days.account.preview(ticket).allowed
    order = days.place("SELL", **fields)
    assert (order.status, order.reason) == ("OPEN", None)
    assert days.place("SELL").reason_code == "NOT_SELLABLE"  # promised to the first one

    days.at(TUE, 16, closes=3)
    after = days.account.snapshot()
    done = next(o for o in after.orders if o.id == order.id)
    assert (done.status, done.average_price) == ("COMPLETE", Decimal(price))
    assert after.positions == []
    assert after.cash == after.starting_cash + 10 * (Decimal(price) - Decimal("100.05"))
    assert days.account.reconcile() == []


def test_the_evening_of_the_purchase_is_too_early_to_sell() -> None:
    days = Days()
    assert days.account.snapshot().positions[0].sellable_quantity == 0
    refused = days.place("SELL")
    assert refused.reason_code == "NOT_SELLABLE"
    assert "settle next session" in (refused.reason or "")


def test_shares_bought_today_cannot_be_sold_today() -> None:
    days = Days()
    days.at(TUE, 10)
    days.account.use_trades({"A": Decimal(104)}, TUE)
    bought = days.place("BUY")
    days.account.accept_order(bought.id)
    fill = OrderFilled(
        order_id=bought.id,
        fill_id=fill_id(bought.id, 0),
        quantity=Quantity(10),
        price=Price("104"),
        at=days.now,
    )
    days.account.book(fill)
    days.at(TUE, 14)
    held = days.account.snapshot().positions[0]
    assert (held.quantity, held.sellable_quantity) == (20, 10)
    refused = days.place("SELL", quantity=11)
    assert refused.reason_code == "NOT_SELLABLE"
    assert "10 bought this session settle next session" in (refused.reason or "")
    days.account.accept_order(days.place("SELL", quantity=10).id)
    days.at(WED, 10)
    assert days.account.snapshot().positions[0].sellable_quantity == 10
    assert days.account.reconcile() == []
