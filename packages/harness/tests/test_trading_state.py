"""Who may change the trading state, what each state takes, and the event every change makes."""

from __future__ import annotations

from typing import get_args

import pytest
from harness.orders import OrderTicket, Side
from harness.paper import PaperAccount, RiskLimits
from harness.risk.state import (
    DAILY_LOSS_RULE,
    Actor,
    ActorKind,
    ChangeRefused,
    TradingState,
    allows,
    change_state,
)
from harness.testing import FrameProvider, SessionClock, frame

STATES: tuple[TradingState, ...] = get_args(TradingState)
ADMIN = Actor(ActorKind.PERSON, "arun", admin=True, fresh_login=True)
ACTORS = {
    "admin, fresh login": ADMIN,
    "admin, old login": Actor(ActorKind.PERSON, "arun", admin=True),
    "not an admin": Actor(ActorKind.PERSON, "guest", fresh_login=True),
    "system": Actor(ActorKind.SYSTEM, "core", admin=True, fresh_login=True),
    "agent": Actor(ActorKind.AGENT, "chat", admin=True, fresh_login=True),
    "daily loss": DAILY_LOSS_RULE,
    "another rule": Actor(ActorKind.RULE, "DRAWDOWN", admin=True, fresh_login=True),
}
PEOPLE = {"admin, fresh login", "admin, old login", "not an admin"}
MAY = {
    "HALTED": set(ACTORS) - {"agent"},
    "REDUCING": PEOPLE | {"daily loss"},
    "ACTIVE": {"admin, fresh login"},
}


def account(*closes: float, limits: RiskLimits | None = None) -> PaperAccount:
    provider = FrameProvider(frame({"A": list(closes)}), 1)
    return PaperAccount(provider, limits=limits, clock=SessionClock(provider))


def put(acc: PaperAccount, state: TradingState) -> None:
    acc.set_trading_state(state, actor=ADMIN, reason="set up")
    acc.drain_events()


def ticket(side: Side, quantity: int, price: float | None = None) -> OrderTicket:
    kind = "MARKET" if price is None else "LIMIT"
    return OrderTicket(symbol="A", side=side, quantity=quantity, order_type=kind, price=price)


def holding(shares: int, *closes: float, limits: RiskLimits | None = None) -> PaperAccount:
    """An account that bought ``shares`` and may sell them. ``closes`` follow the purchase."""
    acc = account(100, 100, 100, *closes, limits=limits)
    acc.place_order(ticket("BUY", shares))
    acc.provider.advance(2)
    acc.refresh()
    acc.drain_events()
    return acc


@pytest.mark.parametrize("who", ACTORS)
@pytest.mark.parametrize("to", STATES)
@pytest.mark.parametrize("before", STATES)
def test_who_may_make_each_change(before: TradingState, to: TradingState, who: str) -> None:
    allowed = who in MAY[to]
    if who == "daily loss" and (before, to) == ("HALTED", "REDUCING"):
        allowed = False  # a rule can tighten, never loosen
    acc = account(100)
    put(acc, before)
    if not allowed:
        with pytest.raises(ChangeRefused):
            acc.set_trading_state(to, actor=ACTORS[who], reason="because")
        assert acc.trading_state == before
        assert acc.drain_events() == []
        return
    acc.set_trading_state(to, actor=ACTORS[who], reason="because")
    assert acc.trading_state == to
    if before == to and to != "HALTED":
        assert acc.drain_events() == []  # nothing changed
        return
    (event,) = acc.drain_events()
    assert event.type == "TradingStateChanged"
    assert (event.payload["from"], event.payload["to"]) == (before, to)
    assert event.payload["reason"] == "because"
    assert event.payload["actor"] == {"kind": ACTORS[who].kind.value, "id": ACTORS[who].id}


def test_a_trading_state_change_names_the_orders_to_cancel() -> None:
    acc = holding(10)
    acc.place_order(ticket("BUY", 1, 95))
    acc.place_order(ticket("SELL", 1, 105))
    working = acc._working()

    def cancelled(to: TradingState) -> list[Side]:
        change = change_state("ACTIVE", to, actor=ADMIN, reason="x", working=working)
        return [o.side for o in change.cancel]

    assert {to: cancelled(to) for to in STATES} == {
        "ACTIVE": [],
        "REDUCING": ["BUY"],
        "HALTED": ["BUY", "SELL"],
    }


@pytest.mark.parametrize(("name", "reason"), [("", "because"), ("arun", " ")])
def test_a_trading_state_change_needs_a_name_and_a_reason(name: str, reason: str) -> None:
    actor = Actor(ActorKind.PERSON, name, admin=True, fresh_login=True)
    with pytest.raises(ChangeRefused, match="a name and a reason"):
        change_state("ACTIVE", "HALTED", actor=actor, reason=reason)


@pytest.mark.parametrize(
    ("side", "quantity", "free", "taken_by"),
    [
        ("BUY", 1, 10, {"ACTIVE"}),
        ("SELL", 9, 10, {"ACTIVE", "REDUCING"}),
        ("SELL", 10, 10, {"ACTIVE", "REDUCING"}),
        ("SELL", 11, 10, {"ACTIVE"}),
        ("SELL", 1, 0, {"ACTIVE"}),
        ("SELL", 0, 10, {"ACTIVE"}),
    ],
)
def test_what_each_trading_state_takes(
    side: Side, quantity: int, free: int, taken_by: set[str]
) -> None:
    # In ACTIVE the other checks refuse a sell of too many shares.
    assert {s for s in STATES if allows(s, side, quantity, free)} == taken_by


def test_trading_state_reducing_counts_the_sells_already_waiting() -> None:
    acc = holding(10)
    put(acc, "REDUCING")
    first, second = (acc.place_order(ticket("SELL", 6)) for _ in range(2))
    assert (first.status, second.status) == ("OPEN", "REJECTED")
    assert second.reason_code == "NOT_SELLABLE"


def test_a_trading_state_changed_by_a_limit_names_the_limit() -> None:
    acc = holding(100, 60, limits=RiskLimits(max_daily_loss=1000))
    acc.provider.advance()
    acc.refresh()
    (event,) = [e for e in acc.drain_events() if e.type == "TradingStateChanged"]
    assert event.payload["actor"] == {"kind": "RULE", "id": "DAILY_LOSS"}
    assert "lost" in event.payload["reason"]


def test_halting_again_cancels_with_the_trading_state_unchanged() -> None:
    acc = account(100)
    acc.place_order(ticket("BUY", 1, 95))
    acc.drain_events()
    acc._state, acc._state_reason = "HALTED", "stop"  # as if the cancels had been lost
    acc.set_trading_state("HALTED", actor=ADMIN, reason="stop")
    assert [e.type for e in acc.drain_events()] == ["OrderCanceled"]
