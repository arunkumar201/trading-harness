"""Puts what a run did in one list, and finds the first place where two runs differ.

A cause of a difference is removed in the shared code, never here.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from itertools import zip_longest
from typing import Any

IGNORED_IDS = frozenset(
    {
        "id",  # of an event or an order: made from the account's name
        "account_id",
        "order_id",
        "fill_id",
        "client_order_id",  # the idempotency key, which only a command to core has
        "trace_id",
    }
)
IGNORED_TIMES = frozenset({"at", "placed_at"})
IGNORED = IGNORED_IDS | IGNORED_TIMES
"""The whole list. Nothing else may be left out of the comparison."""

BEFORE = 10


@dataclass(frozen=True)
class Decision:
    signals: list[Any]
    targets: Mapping[str, float]


@dataclass(frozen=True)
class Event:
    day: str
    kind: str
    fields: Mapping[str, Any]
    """Every value by its path, such as ``order.quantity``, without the ignored ones."""

    def __str__(self) -> str:
        found = (self.fields.get(name) for name in _SHORT)
        return " ".join([self.day, self.kind, *(str(v) for v in found if v is not None)])


_SHORT = (
    *("symbol", "strength", "weight", "order.side", "order.quantity", "order.symbol"),
    *("entry.fill.price", "entry.fill.charges", "order.reason_code", "entry.symbol", "ratio"),
    *("equity", "to", "reason"),
)


def story(
    events: Iterable[Mapping[str, Any]], decisions: Mapping[date, Decision], start: date
) -> list[Event]:
    """Signals, targets, then orders, refusals, fills and ledger entries, in the order made.

    ``events`` are the account's own, and ``start`` is the session they begin in. A session starts
    with the fills of older orders, and the strategy decides after them, so its decision goes before
    the first order of the day.
    """
    left = {day.isoformat(): _decision(day.isoformat(), d) for day, d in decisions.items()}
    out: list[Event] = []
    day = start.isoformat()
    for event in events:
        kind, payload = event["type"], event["payload"]
        if kind == "SessionStarted":
            out += left.pop(day, [])
            day = payload["session"]
        elif _from_decision(kind, payload):
            out += left.pop(day, [])
        out.append(Event(day, kind, _flat({"sequence": event["sequence"], **payload})))
    out += left.pop(day, [])
    assert not left, f"decisions on days that the account never saw: {sorted(left)}"
    return out


def _decision(day: str, decision: Decision) -> list[Event]:
    return [
        *(
            Event(day, "Signal", {"symbol": s.symbol, "strength": s.strength})
            for s in decision.signals
        ),
        *(
            Event(day, "Target", {"symbol": symbol, "weight": weight})
            for symbol, weight in decision.targets.items()
        ),
    ]


def _from_decision(kind: str, payload: Mapping[str, Any]) -> bool:
    if kind == "OrderCanceled":
        return bool(payload["order"]["reason_code"] == "CANCELED_BY_USER")
    return kind in ("OrderAccepted", "OrderDenied")


def _flat(value: Any, path: str = "") -> dict[str, Any]:
    if isinstance(value, Mapping):
        items = [(str(name), inside) for name, inside in value.items() if name not in IGNORED]
    elif isinstance(value, list | tuple):
        items = [(str(n), inside) for n, inside in enumerate(value)]
    else:
        return {path: value}
    out: dict[str, Any] = {}
    for name, inside in items:
        out |= _flat(inside, f"{path}.{name}" if path else name)
    return out


def first_difference(backtest: Sequence[Event], paper: Sequence[Event]) -> str | None:
    """The first event that differs, with the ten before it from each side. None if none does."""
    for n, (left, right) in enumerate(zip_longest(backtest, paper)):
        if left == right:
            continue
        lines = [f"Event {n + 1} differs: {left.kind if left else 'none'} in the backtest."]
        for name, side in (("backtest", backtest), ("paper", paper)):
            lines.append(f"--- {name}")
            lines += [f"  {i + 1} {side[i]}" for i in range(max(0, n - BEFORE), min(n, len(side)))]
            lines.append(f"> {n + 1} {side[n] if n < len(side) else '(nothing more)'}")
        if left and right:
            lines.append("--- fields that differ (backtest | paper)")
            for path in sorted(left.fields.keys() | right.fields.keys()):
                a, b = left.fields.get(path), right.fields.get(path)
                if a != b:
                    lines.append(f"  {path}: {json.dumps(a)} | {json.dumps(b)}")
        return "\n".join(lines)
    return None


def assert_same(backtest: Sequence[Event], paper: Sequence[Event]) -> None:
    found = first_difference(backtest, paper)
    if found is not None:
        raise AssertionError(found)


__all__ = ["IGNORED", "Decision", "Event", "assert_same", "first_difference", "story"]
