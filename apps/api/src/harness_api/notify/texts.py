"""The words of the feed: what a saved account event says to a person."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from harness.domain import InstrumentId
from harness.money import inr
from harness.orders import OrderState
from harness_monitoring.notify.base import Severity
from harness_monitoring.notify.outbox import BODY_LIMIT, TITLE_LIMIT, clean_text, one_line

Kind = Literal["order", "trading", "alert", "forecast", "system"]
Facts = Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class Notice:
    event_id: str
    type: str
    kind: Kind
    severity: Severity
    title: str
    body: str
    instrument_id: str | None
    ref_id: str | None
    is_sample: bool
    at: datetime


@dataclass(frozen=True, slots=True)
class _Words:
    title: str
    body: str = ""
    severity: Severity = "info"
    kind: Kind = "order"


def notice_of(saved: Facts, event_type: str, *, sample: bool, at: datetime) -> Notice | None:
    """``saved`` is an outbox row's payload. None for what nobody needs to be told."""
    write = _WORDS.get(saved["type"])
    if write is None:
        return None
    facts = saved["payload"]
    words = write(facts)
    order = facts.get("order")
    return Notice(
        event_id=saved["id"],
        type=event_type,
        kind=words.kind,
        severity=words.severity,
        title=one_line(words.title, TITLE_LIMIT),
        body=clean_text(words.body, BODY_LIMIT),
        instrument_id=None if order is None else str(InstrumentId.of(order["symbol"])),
        ref_id=None if order is None else order["id"],
        is_sample=sample,
        at=at,
    )


def _what(order: Facts) -> str:
    return f"{order['side'].lower()} {order['quantity']} {order['symbol']}"


def _filled(p: Facts) -> _Words:
    order, fill = p["order"], p["entry"]["fill"]
    verb = "Bought" if fill["side"] == "BUY" else "Sold"
    title = f"{verb} {fill['quantity']} {fill['symbol']} at {inr(Decimal(fill['price']))}"
    if order["state"] == OrderState.PARTIALLY_FILLED:
        done, every = order["filled_quantity"], order["quantity"]
        return _Words(title, f"{done} of {every} shares of this paper order are filled.")
    return _Words(title, "The paper order is filled.")


def _stopped(what: str, severity: Severity = "info") -> Callable[[Facts], _Words]:
    return lambda p: _Words(
        f"Paper order {what}: {_what(p['order'])}", p["order"].get("reason") or "", severity
    )


_STATES = {
    "ACTIVE": ("Paper trading is on again", "info"),
    "REDUCING": ("Paper trading may only reduce positions", "warning"),
    "HALTED": ("Paper trading was stopped", "critical"),
}


def _state(p: Facts) -> _Words:
    title, severity = _STATES[p["to"]]
    return _Words(title, p["reason"], severity, "trading")  # type: ignore[arg-type]  # from _STATES


_WORDS: Mapping[str, Callable[[Facts], _Words]] = {
    "OrderFilled": _filled,
    "OrderDenied": _stopped("refused", "warning"),
    "OrderRejected": _stopped("rejected", "warning"),
    "OrderCanceled": _stopped("cancelled"),
    "OrderExpired": _stopped("expired"),
    "OrderUnknown": lambda p: _Words(
        f"The state of a paper order is not known: {_what(p['order'])}", p["reason"], "warning"
    ),
    "TradingStateChanged": _state,
    "LimitsChanged": lambda p: _Words("The risk limits were changed", p["reason"], kind="trading"),
    "StrategyPaused": lambda p: _Words(
        f"Strategy {p['strategy_id']} is paused",
        f"It used its {p['fills']} automatic fills. A person has to let it go on.",
        "warning",
        "trading",
    ),
}
