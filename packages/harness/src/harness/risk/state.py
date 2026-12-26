"""The trading states, which orders each one takes, and who may change them.

* ``ACTIVE`` takes every order.
* ``REDUCING`` takes cancels, and orders that make a position smaller.
* ``HALTED`` takes cancels and questions.

=========================== ==============================================================
Change                      Who may make it
=========================== ==============================================================
any to ``HALTED``           a person, the system or a rule
any to ``REDUCING``         a person, or the daily loss rule while trading is not stopped
any to ``ACTIVE``           a person with the admin role who has just logged in
=========================== ==============================================================

An agent can make none of them.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from harness.orders import Order, Side
from harness.tools import ToolError

TradingState = Literal["ACTIVE", "REDUCING", "HALTED"]


class ActorKind(StrEnum):
    PERSON = "PERSON"
    AGENT = "AGENT"
    """An AI model, such as the chat."""
    SYSTEM = "SYSTEM"
    """Our own code or a script, with no person at the screen."""
    RULE = "RULE"
    """A limit that was reached. Its id is the limit's :class:`harness.risk.ReasonCode`."""


@dataclass(frozen=True, slots=True)
class Actor:
    """Who makes a change. ``admin`` and ``fresh_login`` count only for a person."""

    kind: ActorKind
    id: str
    admin: bool = False
    fresh_login: bool = False

    def to_state(self) -> dict[str, str]:
        return {"kind": self.kind.value, "id": self.id}


DAILY_LOSS_RULE = Actor(ActorKind.RULE, "DAILY_LOSS")


class ChangeRefused(ToolError):
    """This actor may not make this change of the trading state."""


@dataclass(frozen=True, slots=True)
class StateChange:
    before: TradingState
    to: TradingState
    actor: Actor
    reason: str
    cancel: tuple[Order, ...]
    """Waiting orders that the new state doesn't take. The caller must cancel them."""


def require_allowed(before: TradingState, to: TradingState, actor: Actor) -> None:
    """Raise :class:`ChangeRefused` unless ``actor`` may make this change."""
    person = actor.kind is ActorKind.PERSON
    if to == "HALTED":
        if actor.kind is ActorKind.AGENT:
            raise ChangeRefused("An AI agent can't change the trading state.")
    elif to == "REDUCING":
        # From HALTED this allows more trading, so there it takes a person.
        if not person and (actor != DAILY_LOSS_RULE or before == "HALTED"):
            raise ChangeRefused("Only a person can limit trading to sells.")
    elif not person:
        raise ChangeRefused("Only a person can start trading again.")
    elif not actor.admin:
        raise ChangeRefused("Only a person with the admin role can start trading again.")
    elif not actor.fresh_login:
        raise ChangeRefused("Log in again first. Starting trading needs a recent login.")


def change_state(
    before: TradingState,
    to: TradingState,
    *,
    actor: Actor,
    reason: str,
    working: Iterable[Order] = (),
) -> StateChange:
    """The change, with the ``working`` orders to cancel, or :class:`ChangeRefused`."""
    require_allowed(before, to, actor)
    if not actor.id.strip() or not reason.strip():
        raise ChangeRefused("A change of the trading state needs a name and a reason.")
    cancel = tuple(o for o in working if to == "HALTED" or (to == "REDUCING" and o.side == "BUY"))
    return StateChange(before, to, actor, reason, cancel)


_FREEDOM: dict[TradingState, int] = {"HALTED": 0, "REDUCING": 1, "ACTIVE": 2}


def freer(state: TradingState, than: TradingState) -> bool:
    """Whether ``state`` takes orders that ``than`` doesn't."""
    return _FREEDOM[state] > _FREEDOM[than]


def allows(state: TradingState, side: Side, quantity: int, free: int) -> bool:
    """Whether ``state`` takes a new order. Cancels are always taken.

    ``free`` is the shares held that no waiting sell has been promised. Measuring against it keeps
    two sells from turning a position into a short one.
    """
    if state == "ACTIVE":
        return True
    return state == "REDUCING" and side == "SELL" and 0 < quantity <= free


__all__ = [
    "DAILY_LOSS_RULE",
    "Actor",
    "ActorKind",
    "ChangeRefused",
    "StateChange",
    "TradingState",
    "allows",
    "change_state",
    "freer",
    "require_allowed",
]
