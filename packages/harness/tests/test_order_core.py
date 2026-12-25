"""Trading states, risk checks, ledger, events, recovery and replay."""

from __future__ import annotations

import ast
import json
import random
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from itertools import product
from pathlib import Path
from typing import Any

import harness
import pytest
from harness.calendar import IST
from harness.ledger import Entry, Ledger, UnbalancedEntry
from harness.market import ShareAction
from harness.orders import (
    TRANSITIONS,
    VIEW_STATUS,
    IllegalTransition,
    Order,
    OrderState,
    OrderView,
)
from harness.paper import DomainEvent, InstrumentRule, OrderTicket, PaperAccount, RiskLimits
from harness.risk import ReasonCode
from harness.risk.state import Actor, ActorKind
from harness.testing import FrameProvider, SessionClock, frame
from harness.tools import ToolError
from pydantic import ValidationError

PERSON = {"operator": "arun", "reason": "checked"}
ARUN = Actor(ActorKind.PERSON, "arun", admin=True, fresh_login=True)
TRADER: dict[str, Any] = {"actor": ARUN, "reason": "checked"}


def account(
    prices: dict[str, list[float]] | None = None, visible: int = 1, **kwargs: Any
) -> PaperAccount:
    provider = FrameProvider(frame(prices or {"A": [100, 100], "B": [100, 100]}), visible)
    kwargs.setdefault("clock", SessionClock(provider))
    return PaperAccount(provider, **kwargs)


def ticket(symbol: str = "A", side: str = "BUY", quantity: int = 10, **kwargs: Any) -> OrderTicket:
    return OrderTicket(symbol=symbol, side=side, quantity=quantity, **kwargs)


def limit(price: float, **kwargs: Any) -> OrderTicket:
    return ticket(order_type="LIMIT", price=price, **kwargs)


def saved(acc: PaperAccount) -> dict[str, Any]:
    return json.loads(json.dumps(acc.to_state(), allow_nan=False))


def load(state: dict[str, Any], acc: PaperAccount) -> PaperAccount:
    return PaperAccount.from_state(state, acc.provider, clock=acc._clock)


def types(events: list[DomainEvent]) -> list[str]:
    return [e.type for e in events]


# --- order states -----------------------------------------------------------------------------


def _order(state: OrderState) -> Order:
    acc = account()
    acc.place_order(limit(95))
    order = next(iter(acc._book.orders.values()))
    order.state = state
    return order


@pytest.mark.parametrize(("before", "after"), list(product(OrderState, OrderState)))
def test_only_listed_transitions_are_legal(before: OrderState, after: OrderState) -> None:
    order = _order(before)
    if after in TRANSITIONS[before]:
        order.move(after)
        assert order.state is after
    else:
        with pytest.raises(IllegalTransition):
            order.move(after)
        assert order.state is before
    assert order.view().status == VIEW_STATUS[order.state]


def test_finished_orders_never_move() -> None:
    for state in ("DENIED", "FILLED", "CANCELED", "REJECTED", "EXPIRED"):
        assert TRANSITIONS[OrderState(state)] == frozenset()


# --- checks -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("limits", "order", "code"),
    [
        ({}, limit(95.03), "TICK_SIZE"),
        ({}, ticket(order_type="SL-M", trigger_price=105.001), "TICK_SIZE"),
        ({"instrument_rules": {"a": InstrumentRule(tick_size=0.5)}}, limit(95.05), "TICK_SIZE"),
        ({"instrument_rules": {"A": InstrumentRule(lot_size=25)}}, ticket(), "LOT_SIZE"),
        ({"instrument_rules": {"A": InstrumentRule(tradable=False)}}, ticket(), "NOT_TRADABLE"),
        (
            {"instrument_rules": {"A": InstrumentRule(circuit_band_pct=5)}},
            limit(94),
            "CIRCUIT_BAND",
        ),
        ({}, limit(79), "CIRCUIT_BAND"),
        ({}, ticket(order_type="SL-M", trigger_price=121), "CIRCUIT_BAND"),
        ({}, ticket(order_type="SL-M", trigger_price=100), "TRIGGER_PASSED"),
        ({}, limit(89), "PRICE_COLLAR"),
        ({}, ticket(order_type="SL", trigger_price=105, price=116), "PRICE_COLLAR"),
        ({"max_quantity": 9}, ticket(), "MAX_QUANTITY"),
        ({"max_order_value": 999}, ticket(), "MAX_ORDER_VALUE"),
        ({"max_position_pct": 0.05}, ticket(), "MAX_POSITION"),
        ({"max_sector_pct": 0.05}, ticket(), "MAX_SECTOR"),
        ({"max_gross_exposure_pct": 0.05}, ticket(), "MAX_GROSS"),
        ({}, ticket(side="SELL"), "NO_POSITION"),
    ],
)
def test_each_check_denies_with_its_code(
    limits: dict[str, Any], order: OrderTicket, code: str
) -> None:
    acc = account(limits=RiskLimits(**limits))
    before = acc.to_state()
    preview = acc.preview(order)
    assert (preview.allowed, preview.reason_code) == (False, code)
    assert acc.to_state() == before
    view = acc.place_order(order)
    assert (view.status, view.reason_code, view.reason) == ("REJECTED", code, preview.reason)
    assert view.limits_version == 1
    assert acc.snapshot().positions == []
    (event,) = acc.drain_events()
    assert event.type == "OrderDenied"
    assert event.payload["order"]["reason_code"] == code


def test_sector_and_gross_limits_count_other_stocks_and_waiting_buys() -> None:
    acc = account(limits=RiskLimits(max_sector_pct=0.25))
    acc.place_order(ticket())
    acc.place_order(limit(95, symbol="B"))
    assert acc.place_order(ticket("B")).reason_code == "MAX_SECTOR"
    acc = account(limits=RiskLimits(max_gross_exposure_pct=0.25))
    acc.place_order(ticket())
    acc.place_order(limit(95, symbol="B"))
    assert acc.place_order(ticket("B")).reason_code == "MAX_GROSS"


@pytest.mark.parametrize(
    ("now", "allowed"),
    [
        ("2024-01-02T11:00", True),  # the session itself
        ("2024-01-03T11:00", True),  # one session behind
        ("2024-01-04T09:00", True),  # the third session hasn't closed
        ("2024-01-04T11:00", False),
        ("2024-01-01T11:00", False),  # a price from the future
        ("2030-01-01T11:00", False),
    ],
)
def test_prices_must_be_fresh(now: str, allowed: bool) -> None:
    clock = lambda: datetime.fromisoformat(now).replace(tzinfo=UTC)  # noqa: E731
    acc = account(visible=2, clock=clock)
    assert acc.preview(ticket()).reason_code == (None if allowed else "PRICE_STALE")


def test_order_rate_never_blocks_a_cancel() -> None:
    now = [datetime(2024, 1, 1, 11, tzinfo=UTC)]
    acc = account(clock=lambda: now[0], limits=RiskLimits(max_orders_per_second=3))
    waiting = [acc.place_order(limit(95)) for _ in range(3)]
    assert acc.place_order(limit(95)).reason_code == "ORDER_RATE"
    acc = load(saved(acc), acc)  # the count survives a restart
    assert acc.place_order(limit(95)).reason_code == "ORDER_RATE"
    for order in waiting:
        assert acc.cancel_order(order.id).status == "CANCELLED"
    now[0] += timedelta(seconds=1)
    assert acc.place_order(limit(95)).status == "OPEN"
    with pytest.raises(ValueError, match="less than or equal to 9"):
        RiskLimits(max_orders_per_second=10)


@pytest.mark.parametrize("name", ["max_order_value", "max_daily_loss", "tick_size"])
@pytest.mark.parametrize("value", ["1e30", "1e400", "-1", "0", "NaN", "Infinity"])
def test_a_limit_that_is_no_amount_of_money_is_invalid(name: str, value: str) -> None:
    with pytest.raises(ValidationError):
        RiskLimits(**{name: value})


def test_a_strategy_stops_after_its_automatic_fills() -> None:
    acc = account({"A": [100] * 4}, limits=RiskLimits(max_auto_fills_per_strategy=2))
    waiting = acc.place_order(limit(95), strategy_id="s1")
    assert waiting.status == "OPEN"
    for _ in range(2):
        acc.place_order(ticket(), strategy_id="s1")
        acc.provider.advance()
        acc.refresh()
    acc = load(saved(acc), acc)
    assert acc.place_order(ticket(), strategy_id="s1").reason_code == "STRATEGY_PAUSED"
    assert acc.place_order(ticket(), strategy_id="s2").status == "OPEN"
    assert acc.place_order(ticket()).status == "OPEN"
    acc.resume_strategy("s1", **PERSON)
    assert acc.place_order(ticket(), strategy_id="s1").status == "OPEN"


def test_a_paused_strategy_has_no_more_waiting_fills() -> None:
    acc = account({"A": [100, 94]}, limits=RiskLimits(max_auto_fills_per_strategy=1))
    acc.place_order(limit(95), strategy_id="s1")
    acc.place_order(limit(95), strategy_id="s1")
    acc.provider.advance()
    assert [o.status for o in acc.snapshot().orders] == ["CANCELLED", "COMPLETE"]


def test_drawdown_stops_trading_until_a_person_accepts_it() -> None:
    limits = RiskLimits(max_drawdown_pct=3, max_daily_loss=1e6)
    acc = account({"A": [100, 100, 90, 86]}, limits=limits)
    acc.place_order(ticket(quantity=1990))
    acc.provider.advance(2)
    assert acc.snapshot().trading_state == "ACTIVE"
    acc.provider.advance()
    assert acc.snapshot().trading_state == "ACTIVE"
    acc.set_limits(limits.model_copy(update={"max_drawdown_pct": 2}), **PERSON)
    denied = acc.place_order(ticket(quantity=1))
    assert denied.reason_code == "DRAWDOWN"
    assert denied.limits_version == 2
    assert acc.trading_state == "HALTED"
    acc.set_trading_state("ACTIVE", **TRADER)
    assert acc.place_order(ticket(quantity=1)).status == "OPEN"


def test_waiting_buys_meet_the_newest_limits_before_they_fill() -> None:
    acc = account({"A": [100, 94]})
    acc.place_order(limit(95))
    acc.set_limits(RiskLimits(max_position_pct=0.01), **PERSON)
    acc.provider.advance()
    order = acc.snapshot().orders[0]
    assert (order.status, order.reason_code) == ("CANCELLED", "MAX_POSITION")


def test_no_fill_on_the_locked_side_of_the_circuit() -> None:
    acc = account({"A": [100, 100, 100, 80, 82]})
    acc.place_order(ticket())
    acc.provider.advance(2)
    order = acc.place_order(ticket(side="SELL"))
    buy = acc.place_order(ticket())
    acc.provider.advance()
    after = {o.id: o.status for o in acc.snapshot().orders}
    assert (after[order.id], after[buy.id]) == ("OPEN", "COMPLETE")  # there are plenty of sellers
    acc.provider.advance()
    assert next(o for o in acc.snapshot().orders if o.id == order.id).average_price == Decimal(
        "81.95"
    )
    assert acc.reconcile() == []


def test_a_circuit_limit_is_rounded_to_the_tick_and_counted() -> None:
    # 20% above 101.30 is 121.56, but the highest price that can trade is 121.55.
    acc = account({"A": [101.3, 121.55, 121.6]})
    acc.place_order(ticket())
    acc.place_order(limit(101))  # not reached, so no limit held it back
    acc.provider.advance()
    assert {o.status for o in acc.snapshot().orders} == {"OPEN"}
    assert acc.blocked == {"UPPER_BAND": 1}


# --- trading states ---------------------------------------------------------------------------


def test_reducing_takes_only_sells_and_cancels() -> None:
    acc = account({"A": [100] * 3})
    acc.place_order(ticket())
    acc.place_order(limit(95))
    acc.provider.advance(2)
    stop = acc.place_order(ticket(side="SELL", quantity=5, order_type="SL-M", trigger_price=95))
    snapshot = acc.set_trading_state("REDUCING", **TRADER)
    assert (snapshot.trading_state, snapshot.kill_switch.engaged) == ("REDUCING", False)
    assert [o.status for o in snapshot.orders] == ["OPEN", "CANCELLED", "COMPLETE"]
    assert acc.place_order(ticket()).reason_code == "TRADING_REDUCING"
    assert acc.place_order(ticket(side="SELL", quantity=6)).reason_code == "NOT_SELLABLE"
    assert acc.place_order(ticket(side="SELL", quantity=5)).status == "OPEN"
    assert acc.cancel_order(stop.id).status == "CANCELLED"


def test_stop_and_cancel_work_when_prices_are_down() -> None:
    acc = account(clock=lambda: datetime(2024, 1, 1, 11, tzinfo=UTC))
    first, second = acc.place_order(limit(95)), acc.place_order(limit(95))

    def down(*args: object, **kwargs: object) -> None:
        raise ToolError("no prices")

    for read in ("last_session", "panel", "bars", "instruments", "meta"):
        setattr(acc.provider, read, down)
    acc = load(saved(acc), acc)
    assert acc.cancel_order(first.id).status == "CANCELLED"
    snapshot = acc.set_kill_switch(True, "feed is down")
    assert snapshot.trading_state == "HALTED"
    assert {o.id: o.status for o in snapshot.orders}[second.id] == "CANCELLED"
    with pytest.raises(ToolError, match="no prices"):
        acc.place_order(ticket())


# --- ledger and recovery ----------------------------------------------------------------------


def test_ledger_refuses_unbalanced_entries() -> None:
    ledger = Ledger.start(Decimal("100.00"))

    def entry(sequence: int, **postings: str) -> Entry:
        amounts = {k: Decimal(v) for k, v in postings.items()}
        now = datetime(2024, 1, 1, tzinfo=UTC)
        return Entry(sequence, now, now.date(), amounts, "CORRECTION")

    with pytest.raises(UnbalancedEntry, match="sum to zero"):
        ledger.post(entry(1, cash="1.00", charges="-0.99"))
    with pytest.raises(UnbalancedEntry, match="whole paise"):
        ledger.post(entry(1, cash="0.001", charges="-0.001"))
    with pytest.raises(ValueError, match="out of order"):
        ledger.post(entry(2, cash="1.00", charges="-1.00"))
    assert ledger.entries == ()


def test_corrections_are_new_entries() -> None:
    acc = account()
    acc.place_order(ticket())
    before, cash = acc.ledger, acc._book.cash
    acc.drain_events()
    acc.correct({"cash": Decimal("1.00"), "charges": Decimal("-1.00")}, **PERSON)
    assert acc.ledger[:-1] == before
    assert acc._book.cash == cash + 1
    assert acc.reconcile() == []
    assert types(acc.drain_events()) == ["LedgerCorrected"]
    with pytest.raises(ValueError, match="can't correct capital"):
        acc.correct({"cash": Decimal(1), "capital": Decimal(-1)}, **PERSON)
    assert load(saved(acc), acc).trading_state == "ACTIVE"


def _tamper_fill(state: dict[str, Any]) -> None:
    state["ledger"]["entries"][0]["fill"]["quantity"] = 9


@pytest.mark.parametrize(
    "damage",
    [
        lambda s: s.update(cash="999999.00"),
        lambda s: s["positions"]["A"].update(quantity=11),
        lambda s: s["positions"]["A"].update(bought_this_session=0),
        lambda s: s["positions"].clear(),
        lambda s: s["ledger"]["entries"].pop(),
        lambda s: s["ledger"]["entries"].append(s["ledger"]["entries"][0]),
        lambda s: s["orders"][0].update(filled_quantity=0),
        lambda s: s["orders"][1].update(state="UNKNOWN"),
        _tamper_fill,
    ],
)
def test_damaged_books_stay_stopped(damage: Callable[[dict[str, Any]], object]) -> None:
    acc = account()
    acc.place_order(ticket())
    acc.provider.advance()
    acc.place_order(limit(95))
    state = saved(acc)
    damage(state)
    again = load(state, acc)
    assert again.trading_state == "HALTED"
    assert "don't match" in (again.snapshot().trading_state_reason or "")
    assert again.reconcile()
    assert again.place_order(ticket()).reason_code == "TRADING_HALTED"
    with pytest.raises(ToolError, match="books don't match"):
        again.set_trading_state("ACTIVE", **TRADER)
    # Loading it again says nothing new.
    again.drain_events()
    assert load(saved(again), acc).pending_events == ()


def test_books_can_be_rebuilt_from_a_sound_ledger() -> None:
    acc = account()
    acc.place_order(ticket())
    acc.provider.advance()
    right, state = acc.snapshot(), saved(acc)
    state["cash"] = "5.00"
    state["positions"] = {}
    again = load(state, acc)
    assert len(again.rebuild_from_ledger(**PERSON)) == 4
    assert again.reconcile() == []
    assert again.trading_state == "HALTED"
    snapshot = again.set_trading_state("ACTIVE", **TRADER)
    assert snapshot.cash == right.cash
    assert snapshot.positions[0].quantity == 10


def test_an_unknown_order_cannot_be_cancelled_and_does_not_block_stopping() -> None:
    acc = account()
    lost, other = acc.place_order(limit(95)), acc.place_order(limit(94))
    state = saved(acc)
    state["orders"][0]["state"] = "UNKNOWN"
    again = load(state, acc)
    assert again.trading_state == "HALTED"
    with pytest.raises(ToolError, match="isn't confirmed"):
        again.cancel_order(lost.id)
    # Loading stopped trading, which cancelled the order that was still waiting and only that one.
    assert [(o.id, o.status) for o in again.snapshot().orders] == [
        (other.id, "CANCELLED"),
        (lost.id, "OPEN"),
    ]
    again.set_kill_switch(True)
    assert again._book.orders[lost.id].state is OrderState.UNKNOWN
    with pytest.raises(ToolError, match="books don't match"):
        again.set_trading_state("ACTIVE", **TRADER)


def test_old_entries_fold_into_the_opening_balances(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Ledger.fold, "__defaults__", (3,))
    acc = account({"A": [100.0] * 12})
    for day in range(11):
        acc.place_order(ticket())
        if day > 1:
            acc.place_order(ticket(side="SELL", quantity=5))
        acc.provider.advance()
        acc.refresh()
        assert acc.reconcile() == []
        acc = load(saved(acc), acc)
        assert acc.trading_state == "ACTIVE"
    assert len(acc.ledger) == 5  # three kept from earlier sessions, two filled in this one
    assert acc.ledger[-1].sequence == 20
    assert acc.snapshot().positions[0].quantity == 65


def test_saved_state_has_no_floats() -> None:
    acc = account()
    acc.place_order(ticket())
    acc.provider.advance()
    acc.place_order(limit(95))

    def walk(value: Any) -> None:
        assert not isinstance(value, float)
        for child in value.values() if isinstance(value, dict) else value:
            if isinstance(child, dict | list | float):
                walk(child)

    walk(acc.to_state())
    for event in acc.drain_events():
        walk(event.payload)


VERSION_1: dict[str, Any] = {
    "version": 1,
    "synthetic": False,
    "starting_cash": "1000000.00",
    "cash": "998998.31",
    "session": "2024-01-01",
    "day_start_equity": "1000000.00",
    "realised": "0.00",
    "charges": "1.19",
    "costs": "zerodha",
    "slippage_bps": "5.0000",
    "limits": {
        "max_order_value": 200000,
        "max_position_pct": 25,
        "max_open_positions": 10,
        "max_daily_loss": 30000,
    },
    "kill_switch": {"engaged": False, "reason": None},
    "positions": {
        "A": {"quantity": 10, "cost": "1000.50", "last_price": "100.00", "bought_this_session": 10}
    },
    "orders": [
        {
            "id": "paper-0123456789ab",
            "symbol": "A",
            "side": "BUY",
            "quantity": 10,
            "order_type": "MARKET",
            "price": None,
            "trigger_price": None,
            "client_order_id": "c1",
            "placed_at": "2024-01-01T11:00:00+00:00",
            "status": "COMPLETE",
            "triggered": False,
            "average_price": "100.05",
            "charges": "1.19",
            "reason": None,
        },
        {
            "id": "paper-ba9876543210",
            "symbol": "B",
            "side": "BUY",
            "quantity": 1,
            "order_type": "LIMIT",
            "price": "95.00",
            "trigger_price": None,
            "client_order_id": None,
            "placed_at": "2024-01-01T11:01:00+00:00",
            "status": "OPEN",
            "triggered": False,
            "average_price": None,
            "charges": "0.00",
            "reason": None,
        },
    ],
}


def test_the_earlier_state_is_migrated() -> None:
    acc = account({"A": [100, 100], "B": [100, 94]})
    again = load(VERSION_1, acc)
    assert again.trading_state == "ACTIVE"
    assert again.reconcile() == []
    assert again.place_order(ticket(client_order_id="c1")).id == "paper-0123456789ab"
    assert again.snapshot().positions[0].sellable_quantity == 0
    acc.provider.advance()
    assert [o.status for o in again.snapshot().orders] == ["COMPLETE", "COMPLETE"]
    assert again.place_order(ticket(side="SELL")).status == "OPEN"
    assert saved(again)["version"] == 2
    assert load(saved(again), acc).trading_state == "ACTIVE"

    assert load({**VERSION_1, "cash": "1.00"}, acc).trading_state == "HALTED"
    stopped = load({**VERSION_1, "kill_switch": {"engaged": True, "reason": "lunch"}}, acc)
    assert stopped.snapshot().kill_switch.reason == "lunch"


def test_a_state_goes_only_to_its_own_account() -> None:
    acc = account(account_id="one")
    with pytest.raises(ValueError, match="another account"):
        PaperAccount.from_state(acc.to_state(), acc.provider, account_id="two")
    with pytest.raises(ValueError, match="version 3"):
        load({"version": 3}, acc)


# --- events, replay and crashes ---------------------------------------------------------------


def test_events_tell_the_story() -> None:
    acc = account({"A": [100, 100, 100]})
    acc.place_order(ticket())
    acc.provider.advance()
    waiting = acc.place_order(limit(95))
    acc.place_order(ticket(side="SELL"))
    acc.cancel_order(waiting.id)
    acc.set_limits(RiskLimits(max_quantity=5), **PERSON)
    acc.set_kill_switch(True, "lunch")
    acc.provider.advance()
    acc.set_kill_switch(False, "back", actor=ARUN)
    events = acc.drain_events()
    assert types(events) == [
        "OrderAccepted",
        "SessionStarted",
        "OrderFilled",
        "OrderAccepted",
        "OrderDenied",
        "OrderCanceled",
        "LimitsChanged",
        "TradingStateChanged",
        "SessionStarted",
        "TradingStateChanged",
    ]
    assert [e.sequence for e in events] == list(range(1, 11))
    assert len({e.id for e in events}) == 10
    assert events[-1].payload["actor"] == {"kind": "PERSON", "id": "arun"}
    assert events[-1].payload["operator"] == "arun"
    assert events[-1].payload["from"] == "HALTED"
    assert (events[6].payload["from"]["version"], events[6].payload["to"]["version"]) == (1, 2)
    assert acc.drain_events() == []


class Session:
    """A repeatable run: prices, a list of steps, and a clock that only the step number moves."""

    def __init__(self, seed: int, steps: int) -> None:
        rng = random.Random(seed)  # noqa: S311
        rows = steps // 8 + 2
        self.prices = {
            s: [round(100 * rng.uniform(0.9, 1.1) / 0.05) * 0.05 for _ in range(rows)]
            for s in "ABC"
        }
        self.steps: list[tuple[str, Any]] = []
        for n in range(steps):
            if n % 8 == 7:
                self.steps.append(("next", None))
            elif rng.random() < 0.1:
                self.steps.append(("cancel", rng.random()))
            elif rng.random() < 0.03:
                self.steps.append(("stop", None))
            else:
                self.steps.append(("order", self._ticket(rng, n)))
        self.reset()

    @staticmethod
    def _ticket(rng: random.Random, n: int) -> OrderTicket:
        kind = rng.choice(["MARKET", "MARKET", "LIMIT", "SL", "SL-M"])
        near = round(round(100 * rng.uniform(0.93, 1.07) / 0.05) * 0.05, 2)
        extra: dict[str, float] = {}
        if kind in ("LIMIT", "SL"):
            extra["price"] = near
        if kind in ("SL", "SL-M"):
            extra["trigger_price"] = near
        return ticket(
            rng.choice("ABC"),
            rng.choice(["BUY", "BUY", "SELL"]),
            rng.choice([5, 10, 400]),
            order_type=kind,
            client_order_id=f"c{n}",
            **extra,
        )

    def reset(self) -> None:
        self.provider = FrameProvider(frame(self.prices), 1)
        self.now = datetime(2024, 1, 1, 11, tzinfo=UTC)

    def clock(self) -> datetime:
        return self.now

    def new(self) -> PaperAccount:
        limits = RiskLimits(max_open_positions=2, max_position_pct=10)
        return PaperAccount(self.provider, 500_000, limits, clock=self.clock)

    def load(self, text: str) -> PaperAccount:
        return PaperAccount.from_state(json.loads(text), self.provider, clock=self.clock)

    def begin(self, n: int) -> None:
        """What the outside world does before step ``n``. It happens once, crash or no crash."""
        if self.steps[n][0] == "next":
            self.provider.advance()
        day = self.provider.last_session()
        self.now = datetime(day.year, day.month, day.day, 11, tzinfo=UTC) + timedelta(seconds=2 * n)

    def do(self, acc: PaperAccount, n: int) -> None:
        kind, detail = self.steps[n]
        if kind == "next":
            acc.refresh()
        elif kind == "order":
            acc.place_order(detail)
        elif kind == "stop":
            acc.set_kill_switch(True, "drill")
            acc.set_trading_state("ACTIVE", **TRADER)
        else:
            waiting = [o for o in acc.snapshot().orders if o.status == "OPEN"]
            if waiting:
                acc.cancel_order(waiting[int(detail * len(waiting))].id)


def _dump(events: list[DomainEvent]) -> list[str]:
    return [e.model_dump_json() for e in events]


def _uninterrupted(session: Session) -> tuple[list[str], list[str]]:
    session.reset()
    acc, states, events = session.new(), [], []
    for n in range(len(session.steps)):
        session.begin(n)
        session.do(acc, n)
        assert acc.reconcile() == []
        states.append(json.dumps(acc.to_state()))
        events += _dump(acc.drain_events())
    return states, events


@pytest.mark.parametrize("seed", range(3))
def test_a_replay_is_byte_identical(seed: int) -> None:
    session = Session(seed, 400)
    states, events = _uninterrupted(session)
    assert _uninterrupted(session) == (states, events)
    kinds = {json.loads(e)["type"] for e in events}
    assert {"OrderFilled", "OrderDenied", "OrderCanceled", "OrderTriggered"} <= kinds


@pytest.mark.parametrize("seed", range(3))
def test_crashes_at_100_random_points_lose_and_double_nothing(seed: int) -> None:
    """The process dies either before the save or just after it, then the caller tries again."""
    session = Session(seed, 400)
    states, expected = _uninterrupted(session)
    rng = random.Random(seed)  # noqa: S311
    crashes = {n: rng.choice(["before save", "after save"]) for n in rng.sample(range(400), 100)}

    session.reset()
    stored, events = json.dumps(session.new().to_state()), []
    for n in range(400):
        session.begin(n)
        for _ in range(2):
            acc = session.load(stored)
            assert acc.trading_state == "ACTIVE"
            session.do(acc, n)
            if crashes.get(n) == "before save":
                del crashes[n]
                continue  # memory and undrained events are gone
            stored = json.dumps(acc.to_state())
            events += _dump(acc.drain_events())
            assert acc.reconcile() == []
            # A cancel or a stop has no idempotency key, so only the others are sent again.
            if crashes.pop(n, None) is None or session.steps[n][0] in ("cancel", "stop"):
                break
        assert stored == states[n]
    assert events == expected
    fills = [json.loads(e)["payload"]["entry"] for e in events if '"OrderFilled"' in e]
    assert len({f["fill"]["order_id"] for f in fills}) == len(fills) > 50
    assert all(sum(map(Decimal, f["postings"].values())) == 0 for f in fills)


@pytest.mark.parametrize("seed", range(3))
def test_no_buy_passes_a_broken_limit(seed: int) -> None:
    session = Session(seed, 400)
    acc, bought = session.new(), 0
    for n in range(400):
        session.begin(n)
        session.do(acc, n)
        fills = [e.payload["entry"]["fill"] for e in acc.drain_events() if e.type == "OrderFilled"]
        assert len(acc._book.positions) <= 2
        for fill in fills:
            if fill["side"] == "BUY" and fill["symbol"] in acc._book.positions:
                bought += 1
                assert fill["quantity"] * Decimal(fill["price"]) <= 200_000
                # Charges come off equity after the check, hence the small allowance.
                share = acc._book.positions[fill["symbol"]].value / acc._equity() * 100
                assert share <= Decimal("10.05")
    assert bought > 20


def test_preview_changes_nothing_even_in_a_new_session() -> None:
    acc = account({"A": [100, 94, 94]})
    acc.place_order(limit(95))
    acc.drain_events()
    acc.provider.advance()
    before = acc.to_state()
    preview = acc.preview(ticket())
    assert preview.allowed
    assert preview.estimated_price == Decimal("94.05")
    assert preview.estimated_value == 940.5
    assert acc.to_state() == before
    assert acc.pending_events == ()
    acc.place_order(ticket())
    acc.provider.advance()
    order = acc.snapshot().orders[0]
    assert (order.average_price, order.charges) == (Decimal("94.05"), preview.estimated_charges)


# --- package rule -----------------------------------------------------------------------------


def test_the_package_imports_no_web_database_or_llm_library() -> None:
    banned = {
        *("fastapi", "starlette", "uvicorn", "httpx", "requests", "aiohttp", "websockets"),
        *("redis", "sqlalchemy", "asyncpg", "psycopg", "sqlite3", "alembic", "harness_api"),
        *("langchain", "langchain_core", "langgraph", "google", "openai", "anthropic"),
    }
    for path in Path(harness.__file__).parent.glob("**/*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            assert not {n.split(".")[0] for n in names} & banned, path


def test_dates_come_from_the_provider() -> None:
    assert account().snapshot().as_of == date(2024, 1, 1)


# --- an order never fills at a price that was known when it was placed --------------------------


def test_an_order_waits_for_a_later_close() -> None:
    acc = account({"A": [100, 104]})
    placed = acc.place_order(ticket())
    assert (placed.status, placed.filled_quantity) == ("OPEN", 0)
    assert acc.snapshot().cash == 1_000_000
    acc.provider.advance()
    filled = acc.snapshot().orders[0]
    assert (filled.status, filled.average_price) == ("COMPLETE", Decimal("104.1"))


@pytest.mark.parametrize("hour", [15, 16])
def test_late_prices_do_not_let_an_order_fill_in_the_past(hour: int) -> None:
    # Data still ends on Monday, but Tuesday's close (worked out from 15:00 IST) is already known.
    now = datetime(2024, 1, 2, hour, 30, tzinfo=IST)
    acc = account({"A": [100, 90, 104]}, clock=lambda: now)
    acc.place_order(ticket())
    acc.provider.advance()
    assert acc.snapshot().orders[0].status == "OPEN"
    acc.provider.advance()
    assert acc.snapshot().orders[0].average_price == Decimal("104.1")


# --- splits and bonuses ------------------------------------------------------------------------


def _split_account(
    closes: list[float], on: int, ratio: float, **kwargs: Any
) -> tuple[PaperAccount, FrameProvider]:
    """``closes`` are as traded. The split takes effect on the session at index ``on``."""
    prices = frame({"A": closes})
    action = ShareAction(symbol="A", ex_date=prices.index[on].date(), ratio=ratio)
    provider = FrameProvider(prices, 1, actions=[action])
    return PaperAccount(provider, clock=SessionClock(provider), **kwargs), provider


def test_a_split_keeps_the_account_whole() -> None:
    limits = RiskLimits(max_daily_loss=1000)
    acc, provider = _split_account([100, 100, 50], on=2, ratio=2, limits=limits)
    acc.place_order(ticket(quantity=100))
    provider.advance()
    before = acc.snapshot()
    provider.advance()
    after = acc.snapshot()
    assert after.trading_state == "ACTIVE"
    assert after.positions[0].quantity == 200
    assert after.positions[0].average_price == Decimal("50.03")
    assert after.equity == before.equity
    assert after.cash == before.cash
    assert acc.reconcile() == []
    assert load(saved(acc), acc).snapshot() == after


def test_a_bonus_pays_cash_for_part_of_a_share() -> None:
    acc, provider = _split_account([150, 150, 100], on=2, ratio=1.5)
    acc.place_order(ticket(quantity=5))
    provider.advance()
    before = acc.snapshot()
    provider.advance()
    after = acc.snapshot()
    assert after.positions[0].quantity == 7
    assert after.cash == pytest.approx(before.cash + 50)
    assert acc.reconcile() == []
    assert acc.place_order(ticket(side="SELL", quantity=7)).status == "OPEN"


def test_a_split_cancels_orders_priced_before_it() -> None:
    acc, provider = _split_account([100, 50], on=1, ratio=2)
    acc.place_order(limit(95))
    provider.advance()
    order = acc.snapshot().orders[0]
    assert (order.status, order.reason_code) == ("CANCELLED", "CORPORATE_ACTION")


def test_a_split_is_applied_once_when_catching_up() -> None:
    acc, provider = _split_account([100, 100, 100, 50, 50], on=3, ratio=2)
    acc.place_order(ticket(quantity=10))
    provider.advance()
    assert acc.snapshot().positions[0].quantity == 10
    provider.advance(3)
    assert acc.snapshot().positions[0].quantity == 20
    assert acc.reconcile() == []


def test_a_split_cancels_every_waiting_order_even_one_placed_on_the_day() -> None:
    # A 1 for 10 consolidation. The sell is placed on the ex-date, before that day's data arrives,
    # so it still counts the old shares.
    prices = frame({"A": [10.0, 10.0, 10.0, 100.0]})
    ex_date = prices.index[3].date()
    provider = FrameProvider(prices, 1, [ShareAction(symbol="A", ex_date=ex_date, ratio=0.1)])
    morning = datetime.combine(ex_date, time(10), tzinfo=IST)
    late = [False]
    clock = SessionClock(provider)
    acc = PaperAccount(provider, clock=lambda: morning if late[0] else clock())
    acc.place_order(ticket(quantity=1500))
    provider.advance(2)
    acc.refresh()
    late[0] = True
    sell = acc.place_order(ticket(side="SELL", quantity=1500))
    stop = acc.place_order(ticket(side="SELL", quantity=1, order_type="SL-M", trigger_price=9))
    assert stop.status == "REJECTED"  # all shares are already promised to the sell
    provider.advance()
    after = acc.snapshot()
    order = next(o for o in after.orders if o.id == sell.id)
    assert (order.status, order.reason_code) == ("CANCELLED", "CORPORATE_ACTION")
    assert after.positions[0].quantity == 150
    assert acc.reconcile() == []


def order(acc: PaperAccount, order_id: str) -> OrderView:
    return next(o for o in acc.snapshot().orders if o.id == order_id)


# --- changing an order --------------------------------------------------------------------------


def test_a_change_keeps_the_order_and_says_what_it_was() -> None:
    acc = account()
    placed = acc.place_order(limit(95))
    acc.drain_events()
    done = acc.modify_order(placed.id, quantity=20, price=Decimal(96))
    assert done.refused is None
    assert (done.order.id, done.order.quantity, done.order.price) == (placed.id, 20, 96)
    assert (done.order.status, done.order.placed_at) == ("OPEN", placed.placed_at)
    (event,) = acc.drain_events()
    assert event.type == "OrderModified"
    assert event.payload["before"] == {"quantity": 10, "price": "95", "trigger_price": None}
    again = load(saved(acc), acc)
    assert saved(again) == saved(acc)


def test_the_same_values_change_nothing() -> None:
    acc = account()
    placed = acc.place_order(limit(95))
    before = saved(acc)
    assert acc.modify_order(placed.id, quantity=10, price=Decimal(95)).order == placed
    assert saved(acc) == before


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"quantity": 3000}, "MAX_ORDER_VALUE"),
        ({"price": Decimal(50)}, "CIRCUIT_BAND"),
        ({"price": Decimal("95.01")}, "TICK_SIZE"),
        ({"quantity": 1600}, "INSUFFICIENT_CASH"),
    ],
)
def test_every_limit_is_checked_again_and_a_refusal_leaves_the_order(
    change: dict[str, Any], code: str
) -> None:
    acc = account(
        starting_cash=150_000, limits=RiskLimits(max_position_pct=100, max_sector_pct=100)
    )
    placed = acc.place_order(limit(95))
    before = saved(acc)["orders"]
    done = acc.modify_order(placed.id, **change)
    assert done.refused is not None and done.refused.code == code
    assert done.order == placed
    assert saved(acc)["orders"] == before


def test_an_order_does_not_count_against_itself() -> None:
    acc = account(
        starting_cash=100_000, limits=RiskLimits(max_position_pct=100, max_sector_pct=100)
    )
    bought = acc.place_order(limit(95, quantity=1000))
    assert acc.modify_order(bought.id, quantity=1040).refused is None  # all the cash there is

    acc = account({"A": [100, 100, 100]})
    acc.place_order(ticket(quantity=10))
    acc.provider.advance(2)  # type: ignore[attr-defined]
    selling = acc.place_order(limit(105, side="SELL", quantity=8))
    assert acc.modify_order(selling.id, quantity=10).refused is None
    more = acc.modify_order(selling.id, quantity=11).refused
    assert more is not None and more.code == "NOT_SELLABLE"


def test_a_change_after_a_loss_limit_stops_trading() -> None:
    acc = account({"A": [100, 100, 90], "B": [100, 100, 100]})
    acc.place_order(ticket(quantity=1000))
    acc.provider.advance(2)  # type: ignore[attr-defined]
    waiting = acc.place_order(limit(95, symbol="B"))
    acc.set_limits(RiskLimits(max_daily_loss=Decimal(5000)), **PERSON)
    done = acc.modify_order(waiting.id, quantity=5)
    assert done.refused is not None and done.refused.code == ReasonCode.DAILY_LOSS
    assert acc.trading_state == "HALTED"
    assert (done.order.status, done.order.quantity) == ("CANCELLED", 10)


def test_a_finished_order_and_a_wrong_change_are_refused() -> None:
    acc = account()
    placed = acc.place_order(limit(95))
    with pytest.raises(ValidationError, match="doesn't take trigger_price"):
        acc.modify_order(placed.id, trigger_price=Decimal(94))
    with pytest.raises(ValidationError):
        acc.modify_order(placed.id, quantity=0)
    acc.cancel_order(placed.id)
    with pytest.raises(ToolError, match="already cancelled"):
        acc.modify_order(placed.id, quantity=5)
    with pytest.raises(ToolError, match="no paper order"):
        acc.modify_order("nope", quantity=5)


def test_an_order_that_an_adapter_holds_is_not_changed() -> None:
    acc = account()
    acc.use_trades({"A": Decimal(100)}, acc.snapshot().as_of)
    placed = acc.place_order(limit(95))
    acc.accept_order(placed.id)
    with pytest.raises(ToolError, match="Cancel it"):
        acc.modify_order(placed.id, quantity=5)


def test_a_stop_that_was_triggered_is_a_plain_limit_order() -> None:
    acc = account({"A": [100, 104, 104, 100]})
    stop = acc.place_order(ticket(order_type="SL", trigger_price=102, price=103))
    acc.provider.advance()  # type: ignore[attr-defined]
    assert order(acc, stop.id).status == "OPEN"
    with pytest.raises(ToolError, match="already been triggered"):
        acc.modify_order(stop.id, trigger_price=Decimal(106))
    assert acc.modify_order(stop.id, price=Decimal(101)).refused is None  # below the old trigger
    acc.provider.advance(2)  # type: ignore[attr-defined]
    assert order(acc, stop.id).average_price == 100


# --- starting again -----------------------------------------------------------------------------


def _traded() -> PaperAccount:
    acc = account({"A": [100, 100, 104, 104, 104], "B": [50, 50, 50, 50, 50]})
    acc.place_order(ticket(quantity=10, client_order_id="first"))
    acc.place_order(ticket("B", quantity=4))
    acc.provider.advance()  # type: ignore[attr-defined]
    acc.place_order(limit(95, quantity=3))
    return acc


def test_a_reset_starts_with_the_chosen_cash_and_keeps_the_ledger() -> None:
    acc = _traded()
    acc.drain_events()
    entries = acc.ledger
    shown = acc.reset(Decimal("250000.50"), **PERSON)
    assert (shown.cash, shown.equity, shown.starting_cash) == (Decimal("250000.50"),) * 3
    assert (shown.realised_pnl, shown.unrealised_pnl, shown.charges_paid) == (0, 0, 0)
    assert (shown.positions, shown.orders) == ([], [])
    assert shown.reset_at is not None
    assert acc.ledger[: len(entries)] == entries  # nothing booked before was touched
    assert acc.reconcile() == []
    events = acc.drain_events()
    assert types(events) == ["OrderCanceled", "LedgerCorrected", "LedgerCorrected", "AccountReset"]
    assert events[0].payload["order"]["reason_code"] == "ACCOUNT_RESET"
    assert events[-1].payload["before"]["starting_cash"] == "1000000.00"
    again = load(saved(acc), acc)
    assert saved(again) == saved(acc)
    assert again.trading_state == "ACTIVE"
    # An order from before can't be placed a second time by a late repeat.
    assert again.place_order(ticket(quantity=10, client_order_id="first")).status == "COMPLETE"


def test_a_reset_does_not_start_trading() -> None:
    acc = _traded()
    acc.set_kill_switch(True, "Lunch", actor=ARUN)
    shown = acc.reset(Decimal(10_000), **PERSON)
    assert (shown.trading_state, shown.trading_state_reason) == ("HALTED", "Lunch")


def test_folding_goes_on_after_a_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("harness.ledger.Ledger.fold.__defaults__", (0,))
    acc = _traded()
    acc.reset(Decimal(200_000), **PERSON)
    acc.place_order(ticket(quantity=5))
    acc.provider.advance(2)  # type: ignore[attr-defined]
    acc.snapshot()
    assert acc.reconcile() == []
    assert load(saved(acc), acc).snapshot().positions[0].quantity == 5


def test_what_can_not_be_reset() -> None:
    acc = _traded()
    for cash in (Decimal(0), Decimal(-5), Decimal("NaN"), Decimal("0.001")):
        with pytest.raises(ValueError, match="starting cash"):
            acc.reset(cash, **PERSON)
    with pytest.raises(ToolError, match="name of the person"):
        acc.reset(Decimal(1000), operator="", reason="x")
    state = json.loads(json.dumps(acc.to_state()))
    state["cash"] = "5.00"
    broken = load(state, acc)
    with pytest.raises(ToolError, match="books don't match"):
        broken.reset(Decimal(1000), **PERSON)
