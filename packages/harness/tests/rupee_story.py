"""A rupee account through all that can happen to one, for ``test_saved_rupee_accounts``.

``saved/rupee_accounts.json`` is what the version before accounts could hold dollars made of it. It
was written there with ``python tests/rupee_story.py``, and must never be written again.
"""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from harness.calendar import IST
from harness.intraday import OpenSession, Trade
from harness.market import ShareAction
from harness.orders import OrderTicket
from harness.paper import PaperAccount
from harness.risk import RiskLimits
from harness.risk.state import Actor, ActorKind
from harness.testing import FrameProvider, SessionClock, frame

SAVED = Path(__file__).parent / "saved" / "rupee_accounts.json"
PERSON: dict[str, Any] = {"operator": "arun", "reason": "a reason"}
ARUN = Actor(ActorKind.PERSON, "arun", admin=True, fresh_login=True)


def prices() -> FrameProvider:
    closes = {
        "A": [100, 102.35, 104.1, 70.2, 71, 69.95, 72, 73],
        "B": [250, 251.15, 249, 252, 255, 240, 243.3, 244],
        "BSE:A": [100, 102.4, 104, 70, 71, 70, 72, 73],
        "C": [33.35, 33.4, 33.2, 33, 30.05, 31, 32, 32],
    }
    split = ShareAction(symbol="A", ex_date=date(2024, 1, 4), ratio=1.5)
    return FrameProvider(frame(closes), 1, [split])


def play() -> tuple[list[dict[str, Any]], list[dict[str, Any]], PaperAccount]:
    """The states it was saved in on the way, every event, and the account at the end."""
    provider = prices()
    account = PaperAccount(
        provider, 500_000, clock=SessionClock(provider), account_id="default-story"
    )
    states: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []

    def place(symbol: str, side: str, quantity: int, kind: str = "MARKET", **more: Any) -> str:
        fields = {"symbol": symbol, "side": side, "quantity": quantity, "order_type": kind}
        return account.place_order(OrderTicket.model_validate(fields | more)).id

    def save() -> None:
        nonlocal account
        state = json.loads(json.dumps(account.to_state()))
        states.append(state)
        events.extend(json.loads(e.model_dump_json()) for e in account.drain_events())
        clock = account._clock
        account = PaperAccount.from_state(state, provider, clock=clock)

    save()
    place("A", "BUY", 101, client_order_id="first")
    place("B", "BUY", 40, "LIMIT", price="251.15")
    place("BSE:A", "BUY", 30)
    place("A", "BUY", 100_000)  # refused
    place("A", "SELL", 5)  # refused
    save()
    provider.advance()
    waiting = place("C", "BUY", 700, "LIMIT", price="33.10")
    account.modify_order(waiting, quantity=650, price=Decimal("33.05"))
    place("BSE:A", "BUY", 10)
    save()
    provider.advance()
    account.refresh()
    account.correct({"cash": Decimal("0.50"), "charges": Decimal("-0.50")}, **PERSON)
    place("A", "SELL", 50)
    account.cancel_order(place("B", "SELL", 5, "SL", price="240", trigger_price="245"))
    save()
    provider.advance()  # the split pays cash for part of a share
    account.refresh()
    account.set_limits(RiskLimits(max_daily_loss=Decimal(20_000), max_open_positions=4), **PERSON)
    place("B", "SELL", 40)
    save()
    provider.advance()
    now = account._now()
    account.offer(OpenSession(date(2024, 1, 8)))
    place("C", "BUY", 200)
    later = datetime.combine(date(2024, 1, 8), time(11), IST) + timedelta(seconds=1)
    account.match({"C": Trade(Decimal("30.10"), max(later, now + timedelta(minutes=5)))})
    account.offer(None)
    save()
    account.set_kill_switch(True, "lunch")
    save()
    provider.advance()
    account.set_kill_switch(False, "back", actor=ARUN)
    place("C", "SELL", 100)
    provider.advance()
    account.refresh()
    save()
    place("B", "BUY", 3)
    account.reset(Decimal("250000.00"), **PERSON)
    save()
    place("A", "BUY", 7)
    provider.advance()
    account.refresh()
    save()
    return states, events, account


def written() -> str:
    states, events, account = play()
    shown = json.loads(account.snapshot().model_dump_json())
    risk = json.loads(account.risk().model_dump_json())
    story = {"states": states, "events": events, "shown": shown, "risk": risk}
    return json.dumps(story, indent=1, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    sys.stdout.write(written())
