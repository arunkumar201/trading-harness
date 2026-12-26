"""An account of a company that has several: it follows the company, and counts in its total."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from harness.paper import CompanyRules, OrderTicket, PaperAccount, RiskLimits
from harness.risk import CompanyTotals, ReasonCode
from harness.risk.state import Actor, ActorKind
from harness.testing import FrameProvider, SessionClock, frame
from harness.tools import ToolError

D = Decimal
BOSS = Actor(ActorKind.PERSON, "session:asha", admin=True, fresh_login=True)
TOTALS = CompanyTotals(at_stake=D(0), day=None, loss=D(0), max_at_stake=D(5000), max_loss=D(100))
RULES = CompanyRules(
    limits=RiskLimits(),
    limits_by="session:asha",
    limits_reason="The company's",
    state="ACTIVE",
    state_reason="",
    state_by=BOSS,
    totals=TOTALS,
)


def account(prices: list[float]) -> PaperAccount:
    provider = FrameProvider(frame({"A": prices}), visible=1)
    return PaperAccount(provider, costs="zero", clock=SessionClock(provider))


def following(prices: list[float], **totals: Any) -> PaperAccount:
    made = account(prices)
    made.follow(replace(RULES, totals=replace(TOTALS, **totals)))
    return made


def order(made: PaperAccount, quantity: int, side: Any = "BUY") -> str | None:
    return made.place_order(OrderTicket(symbol="A", side=side, quantity=quantity)).reason_code


def test_a_buy_counts_with_what_the_others_hold() -> None:
    made = following([100, 100], at_stake=D(3000))
    assert order(made, 15) is None
    assert order(made, 5) == ReasonCode.COMPANY_EXPOSURE  # with the order that waits
    assert made.use().at_stake == 1500
    assert "3" not in (made.snapshot().orders[0].reason or "")  # nothing of what they have
    assert made.preview(OrderTicket(symbol="A", side="BUY", quantity=5)).allowed is False


def test_a_waiting_buy_meets_the_total_again_before_it_fills() -> None:
    made = following([100, 100])
    assert order(made, 15) is None
    made.follow(replace(RULES, totals=replace(TOTALS, at_stake=D(4000))))
    made.provider.advance()  # type: ignore[attr-defined]
    shown = made.snapshot().orders[0]
    assert (shown.status, shown.reason_code) == ("CANCELLED", ReasonCode.COMPANY_EXPOSURE)


def test_a_loss_together_stops_buys_and_no_sells() -> None:
    made = following([100, 100, 100, 96])
    assert order(made, 10) is None
    for _ in range(3):
        made.provider.advance()  # type: ignore[attr-defined]
        made.refresh()
    assert made.use().loss == 40
    today = made.use().day
    made.follow(replace(RULES, totals=replace(TOTALS, loss=D(59), day=today)))
    assert order(made, 1) is None
    made.follow(replace(RULES, totals=replace(TOTALS, loss=D(60), day=today)))
    assert order(made, 1) == ReasonCode.COMPANY_DAILY_LOSS
    assert order(made, 10, "SELL") is None
    assert made.trading_state == "ACTIVE"
    # What the others lost on an earlier day is over.
    made.follow(replace(RULES, totals=replace(TOTALS, loss=D(999), day=date(2024, 1, 1))))
    assert order(made, 1) is None


def test_totals_that_cannot_be_read_deny() -> None:
    made = following([100, 100], at_stake=D("NaN"))
    assert order(made, 1) == ReasonCode.INPUT_MISSING


def test_a_stop_that_it_missed_leaves_no_order_waiting() -> None:
    """The company trades again, so the account does too."""
    made = following([100, 100, 100])
    assert order(made, 1) is None
    made.follow(replace(RULES, missed_stop=True))
    shown = made.snapshot()
    assert [(o.status, o.reason_code) for o in shown.orders] == [
        ("CANCELLED", ReasonCode.TRADING_HALTED)
    ]
    assert shown.trading_state == "ACTIVE"


def test_sells_only_after_a_stop_that_it_missed_is_still_a_stop() -> None:
    made = account([100, 100])
    made.follow(replace(RULES, state="REDUCING", state_reason="x", missed_stop=True))
    assert made.trading_state == "HALTED"


def test_it_stops_with_the_company_and_never_starts_with_it() -> None:
    made = account([100, 100])
    assert order(made, 1) is None
    made.drain_events()
    stopped = replace(RULES, state="HALTED", state_reason="Look at this")
    made.follow(stopped)
    assert (made.trading_state, made.snapshot().trading_state_reason) == ("HALTED", "Look at this")
    assert made.snapshot().orders[0].status == "CANCELLED"
    (changed, _) = made.drain_events()
    assert changed.payload["actor"] == {"kind": "PERSON", "id": "session:asha"}
    made.follow(stopped)
    made.follow(RULES)
    assert made.trading_state == "HALTED"
    assert made.drain_events() == []


def test_only_sells_when_the_company_says_so() -> None:
    made = account([100, 100])
    made.follow(replace(RULES, state="REDUCING", state_reason="Careful"))
    assert order(made, 1) == ReasonCode.TRADING_REDUCING


def test_it_stops_without_prices(monkeypatch: pytest.MonkeyPatch) -> None:
    made = account([100, 100])
    assert order(made, 1) is None

    def away(*_: Any) -> Any:
        raise ToolError("no prices")

    now = made._now()
    monkeypatch.setattr(made, "_clock", lambda: now)
    for name in ("last_session", "raw_closes", "instruments", "share_actions"):
        monkeypatch.setattr(made.provider, name, away)
    made.follow(replace(RULES, state="HALTED", state_reason="Now"))
    assert made.trading_state == "HALTED"
    assert made.use().at_stake == 0


def test_it_takes_the_limits_as_they_are_with_their_version() -> None:
    made = account([100, 100])
    limits = RiskLimits(max_order_value=D(150), version=7)
    made.follow(replace(RULES, limits=limits))
    assert made.limits == limits
    (changed,) = made.drain_events()
    assert (changed.type, changed.payload["operator"]) == ("LimitsChanged", "session:asha")
    made.follow(replace(RULES, limits=limits))
    assert made.drain_events() == []
    assert order(made, 2) == ReasonCode.MAX_ORDER_VALUE


@pytest.mark.parametrize("kind", ["LIMIT", "SL"])
def test_a_waiting_order_counts_at_the_most_it_may_pay(kind: str) -> None:
    made = following([100, 100])
    ticket = {"symbol": "A", "side": "BUY", "quantity": 10, "price": 105, "order_type": kind}
    made.place_order(OrderTicket(**ticket, trigger_price=104 if kind == "SL" else None))
    assert made.use().at_stake == 1050
