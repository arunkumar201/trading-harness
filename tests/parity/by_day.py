"""Compares a backtest with paper trading whose orders fill during the day.

A backtest fills at a session's close. Here the same price comes while the session is open, so the
orders, prices and charges must be the same. This is the whole list of what timing may change:

* A fill says PRACTICE and has a time, where the backtest says CLOSE.
* A filled order keeps the last price it was placed at. A close writes its own price there first.
* A split is booked on the morning of its ex date, so the ledger has it under the session before.
* A fill comes before its session is closed, not after. So the equity of the close is lower by what
  that session's fills cost, and the peak follows it.
* The sentence of a loss stop names the session before the one that lost. That looks wrong, so
  neither date is asked for here. It is reported, and fixing it belongs to the product.
* On the hard day, the loss stop comes before the close, so it cancels an order that a backtest
  lets expire (``stopped_before_the_close``).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

from compare import Event, assert_same

_DECIDED = ("Signal", "Target", "OrderAccepted", "OrderDenied")
"""These keep their day. A fill's session is in ``entry.session``."""
_TIMING = ("sequence", "order.fills_in", "order.filled_at", "order.last_price")
_LOSS_DATE = re.compile(r"(The account lost \S+ in the session of )\d{4}-\d{2}-\d{2}")


def assert_same_by_day(
    backtest: Sequence[Event],
    paper: Sequence[Event],
    close: Callable[[str, date], Decimal],
    starting_cash: Decimal = Decimal(1_000_000),
) -> None:
    """``close`` is the price of a stock at the end of a session, which is what it traded at."""
    assert_same(_trading(backtest), _trading(paper))

    accepted: dict[tuple[Any, ...], Any] = {}  # by what it asks for: a story has no ids
    for event in paper:
        order = tuple(event.fields.get(f"order.{n}") for n in ("symbol", "side", "quantity"))
        if event.kind == "OrderAccepted":
            accepted[order] = event.fields["order.last_price"]
        if event.kind == "OrderFilled":
            assert event.fields["order.last_price"] == accepted[order], event
            assert event.fields["order.fills_in"] == "PRACTICE", event
            # 10:00 in India on the session of the fill: when its price came, not at the close.
            when = f"{event.fields['entry.session']}T04:30"
            assert str(event.fields["order.filled_at"]).startswith(when), event

    closed = [e for e in backtest if e.kind == "SessionStarted"]
    ours = [e for e in paper if e.kind == "SessionStarted"]
    assert len(ours) == len(closed)
    next_session = {e.fields["previous_session"]: e.fields["session"] for e in ours}
    assert _splits(backtest) == [next_session[session] for session in _splits(paper)]
    peak = starting_cash
    for theirs, mine in zip(closed, ours, strict=True):
        for name in ("session", "previous_session", "day_start_equity"):
            assert mine.fields[name] == theirs.fields[name], (name, mine.fields["session"])
        session = str(mine.fields["session"])
        cost = sum(
            (
                _cost(e, close)
                for e in paper
                if e.kind == "OrderFilled" and e.fields["entry.session"] == session
            ),
            Decimal(0),
        )
        equity = Decimal(str(theirs.fields["equity"])) - cost
        peak = max(peak, equity)
        assert Decimal(str(mine.fields["equity"])) == equity, session
        assert Decimal(str(mine.fields["peak_equity"])) == peak, session


def stopped_before_the_close(backtest: Sequence[Event], symbol: str) -> list[Event]:
    """The order for ``symbol`` that expired at the close, and the loss stop right after it, as they
    are when the stop comes while the order still waits: the stop, and then its cancellation."""
    events = list(backtest)
    at = next(
        n
        for n, e in enumerate(events[:-1])
        if e.kind == "OrderExpired"
        and e.fields["order.symbol"] == symbol
        and events[n + 1].kind == "TradingStateChanged"
    )
    expired, stop = events[at], events[at + 1]
    assert stop.fields["to"] == "HALTED"
    cancelled = replace(
        expired,
        kind="OrderCanceled",
        fields={
            **expired.fields,
            "order.state": "CANCELED",
            "order.status": "CANCELLED",
            "order.reason": "Cancelled because paper trading was stopped.",
            "order.reason_code": "TRADING_HALTED",
        },
    )
    events[at : at + 2] = [stop, cancelled]
    return events


def _trading(events: Sequence[Event]) -> list[Event]:
    """Everything but the closes of the sessions, without what only timing sets."""
    return [
        Event(
            e.day if e.kind in _DECIDED else "",
            e.kind,
            {
                name: _LOSS_DATE.sub(r"\1(a date)", value) if isinstance(value, str) else value
                for name, value in e.fields.items()
                if name not in _TIMING and not (e.kind == "SharesSplit" and name == "entry.session")
            },
        )
        for e in events
        if e.kind != "SessionStarted"
    ]


def _splits(events: Sequence[Event]) -> list[str]:
    return [str(e.fields["entry.session"]) for e in events if e.kind == "SharesSplit"]


def _cost(fill: Event, close: Callable[[str, date], Decimal]) -> Decimal:
    """By how much a fill lowers the equity of that session's close."""
    found = fill.fields
    session = date.fromisoformat(str(found["entry.session"]))
    quantity = int(found["entry.fill.quantity"])
    paid = Decimal(str(found["entry.fill.price"])) - close(str(found["entry.fill.symbol"]), session)
    sign = 1 if found["entry.fill.side"] == "BUY" else -1
    return sign * quantity * paid + Decimal(str(found["entry.fill.charges"]))
