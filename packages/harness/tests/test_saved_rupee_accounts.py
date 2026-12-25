"""An account with nothing but rupees is what it was before there were purses, to the last byte.

So the version before can still open every one of them, and that is the way back.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from harness.paper import STATE_VERSION, PaperAccount
from harness.testing import SessionClock
from rupee_story import SAVED, play, prices, written

STORY: dict[str, Any] = json.loads(SAVED.read_text(encoding="utf-8"))
_NEW = {"balances", "currency", "total", "priced_on"}


def without_new(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: without_new(v) for k, v in value.items() if k not in _NEW}
    return [without_new(v) for v in value] if isinstance(value, list) else value


@pytest.mark.parametrize("number", range(len(STORY["states"])))
def test_a_saved_account_opens_and_is_saved_again_the_same(number: int) -> None:
    state = STORY["states"][number]
    account = PaperAccount.from_state(state, prices())
    assert account.reconcile() == []
    assert account.trading_state == state["trading_state"]["state"]  # it didn't stop itself
    assert json.dumps(account.to_state()) == json.dumps(state)
    assert state["version"] == STATE_VERSION


def test_the_same_story_gives_the_same_accounts_events_and_figures() -> None:
    now = json.loads(written())
    for before, after in zip(STORY["states"], now["states"], strict=True):
        assert json.dumps(after) == json.dumps(before)
    assert json.dumps(now["events"]) == json.dumps(STORY["events"])
    assert json.dumps(without_new(now["shown"])) == json.dumps(STORY["shown"])
    assert now["risk"] == STORY["risk"]


def test_the_figures_after_the_upgrade_are_those_from_before() -> None:
    provider = prices()
    provider.advance(20)
    clock = SessionClock(provider)
    shown = PaperAccount.from_state(STORY["states"][-1], provider, clock=clock).snapshot()
    before = STORY["shown"]
    (rupees,) = shown.balances
    assert rupees.currency == "INR"
    for name in ("cash", "equity", "starting_cash", "realised_pnl", "unrealised_pnl"):
        assert str(getattr(shown, name)) == str(getattr(rupees, name)) == before[name]
    assert shown.total is None and {p.priced_on for p in shown.positions} == {None}
    assert {p.currency for p in shown.positions} | {o.currency for o in shown.orders} == {"INR"}


def test_an_account_in_the_story_never_has_another_currency() -> None:
    states, events, _ = play()
    assert not any(name in json.dumps([states, events]) for name in ("USD", "purses", '"others"'))
