"""Turns a saved account event into the event that other processes read.

One for one, so the numbers of a stream have no gaps. ``docs/events`` describes the result.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any
from uuid import UUID

from harness.domain import RUPEES, InstrumentId
from harness.events import DomainEvent, EventEnvelope, Payload, envelope_type
from harness.events import catalogue as c
from harness.ledger import POSITION
from harness.markets import currency_of
from harness.orders import OrderState

from harness_api.context import FIRST_ORGANISATION

Facts = Mapping[str, Any]


def to_envelope(saved: Facts, organisation: str = FIRST_ORGANISATION) -> EventEnvelope[Any]:
    """``saved`` is an outbox row of ``organisation``: a ``DomainEvent`` with a ``trace_id``.

    Raises ``LookupError`` or ``ValueError`` for one that can't be told.
    """
    event = DomainEvent.model_validate(saved)
    payload = _PAYLOADS[event.type]({**event.payload, "event_id": event.id})
    return envelope_type(type(payload))(
        event_id=UUID(event.id),
        type=payload.event_type,
        occurred_at=event.at,
        producer="core",
        stream_key=event.account_id,
        sequence=event.sequence,
        trace_id=saved.get("trace_id") or event.id,
        organisation_id=organisation,
        payload=payload,
    )


def _initialized(p: Facts) -> Payload:
    order = p["order"]
    return c.OrderInitialized.model_validate(
        {
            **{name: order[name] for name in _TICKET},
            "order_id": order["id"],
            "instrument_id": InstrumentId.of(order["symbol"]),
            "currency": currency_of(order["symbol"]),
        }
    )


_TICKET = (
    "side",
    "quantity",
    "order_type",
    "price",
    "trigger_price",
    "client_order_id",
    "strategy_id",
    "limits_version",
)


def _plain(kind: type[Payload]) -> Callable[[Facts], Payload]:
    return lambda p: kind.model_validate({"order_id": p["order"]["id"]})


def _stopped(kind: type[Payload]) -> Callable[[Facts], Payload]:
    return lambda p: kind.model_validate(
        {
            "order_id": p["order"]["id"],
            "reason_code": p["order"]["reason_code"] or "NOT_GIVEN",
            "reason": p["order"]["reason"] or "",
        }
    )


def _modified(p: Facts) -> Payload:
    order = p["order"]
    names = ("quantity", "price", "trigger_price", "limits_version")
    return c.OrderModified.model_validate(
        {
            "order_id": order["id"],
            "currency": currency_of(order["symbol"]),
            **{name: order[name] for name in names},
        }
    )


def _filled(p: Facts) -> Payload:
    order, fill = p["order"], p["entry"]["fill"]
    facts = {
        "order_id": order["id"],
        # Saved before fills had ids: each order then filled whole, in one fill.
        "fill_id": fill.get("fill_id") or f"{order['id']}:0",
        "instrument_id": InstrumentId.of(fill["symbol"]),
        **{name: fill[name] for name in ("side", "quantity", "price", "charges")},
        "filled_quantity": order["filled_quantity"],
        "currency": fill.get("currency", RUPEES),
    }
    if order["state"] == OrderState.PARTIALLY_FILLED:
        left = order["quantity"] - order["filled_quantity"]
        return c.OrderPartiallyFilled.model_validate({**facts, "remaining_quantity": left})
    return c.OrderFilled.model_validate(facts)


def _state_changed(p: Facts) -> Payload:
    # Events saved before actors existed carry only a name.
    actor = p.get("actor") or {"kind": "PERSON", "id": p["operator"]}
    return c.TradingStateChanged.model_validate(
        {"actor": actor, "reason": p["reason"], "before": p["from"], "after": p["to"]}
    )


def _by_person(p: Facts) -> dict[str, Any]:
    return {"actor": {"kind": "PERSON", "id": p["operator"]}, "reason": p["reason"]}


def _limits_changed(p: Facts) -> Payload:
    old, new = p["from"], p["to"]
    changes = [
        {"limit": name, "before": _text(old.get(name)), "after": _text(new.get(name))}
        for name in sorted(old.keys() | new.keys())
        if old.get(name) != new.get(name)
    ]
    # The version always changes. Alone it says that a person set the same limits again.
    told = [change for change in changes if change["limit"] != "version"] or changes
    return c.LimitsChanged.model_validate(
        {**_by_person(p), "version": new["version"], "changes": told}
    )


def _text(value: Any) -> str | None:
    return None if value is None else str(value)


def _corrected(p: Facts) -> Payload:
    entry = p["entry"]
    currency = entry.get("currency", RUPEES)
    lines = [
        {"account": _account(a), "currency": currency, "amount": v}
        for a, v in entry["postings"].items()
    ]
    return c.LedgerPosted.model_validate(
        {
            "entry_id": p["event_id"],
            "lines": lines,
            "reason": entry["reason"],
        }
    )


def _account(name: str) -> str:
    if name.startswith(POSITION):
        return f"securities:{InstrumentId.of(name.removeprefix(POSITION))}"
    return name


def _split(p: Facts) -> Payload:
    entry = p["entry"]
    return c.SharesSplit(
        instrument_id=InstrumentId.of(entry["symbol"]), ratio=p["ratio"], shares=entry["shares"]
    )


def _rebuilt(p: Facts) -> Payload:
    told = [
        f"{d['field']} should be {d['expected']}, but is {d['actual']}" for d in p["differences"]
    ]
    return c.BooksRebuilt.model_validate({**_by_person(p), "differences": told})


def _reset(p: Facts) -> Payload:
    return c.AccountReset.model_validate(
        {
            **_by_person(p),
            "starting_cash": p["starting_cash"],
            "equity_before": p["before"]["equity"],
        }
    )


_PAYLOADS: Mapping[str, Callable[[Facts], Payload]] = {
    "OrderInitialized": _initialized,
    "OrderDenied": _stopped(c.OrderDenied),
    "OrderSubmitted": _plain(c.OrderSubmitted),
    "OrderAccepted": _plain(c.OrderAccepted),
    "OrderTriggered": _plain(c.OrderTriggered),
    "OrderModified": _modified,
    "OrderFilled": _filled,
    "OrderCancelRequested": _stopped(c.OrderCancelPending),
    "OrderCanceled": _stopped(c.OrderCanceled),
    "OrderRejected": _stopped(c.OrderRejected),
    "OrderExpired": _plain(c.OrderExpired),
    "OrderUnknown": lambda p: c.OrderUnknown(order_id=p["order"]["id"], reason=p["reason"]),
    "TradingStateChanged": _state_changed,
    "LimitsChanged": _limits_changed,
    "SessionStarted": c.SessionStarted.model_validate,
    "StrategyPaused": c.StrategyPaused.model_validate,
    "StrategyResumed": lambda p: c.StrategyResumed.model_validate(
        {**_by_person(p), "strategy_id": p["strategy_id"]}
    ),
    "LedgerCorrected": _corrected,
    "SharesSplit": _split,
    "BooksRebuilt": _rebuilt,
    "AccountReset": _reset,
}
"""``OrderCancelRejected`` is missing: the paper account never makes one."""

__all__ = ["to_envelope"]
