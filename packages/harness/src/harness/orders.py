"""Orders: what a person asks for, what they see, and the only legal ways an order may move."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from harness.calendar import close_for
from harness.domain import RUPEES
from harness.events import DomainEvent
from harness.markets import currency_of
from harness.money import ZERO, Rupees, exact
from harness.tools import ToolInput

Side = Literal["BUY", "SELL"]
OrderType = Literal["MARKET", "LIMIT", "SL", "SL-M"]
Status = Literal["OPEN", "PARTIAL", "COMPLETE", "CANCELLED", "REJECTED"]


class OrderState(StrEnum):
    INITIALIZED = "INITIALIZED"
    DENIED = "DENIED"
    """Refused by our own checks. It never reached the market."""
    SUBMITTED = "SUBMITTED"
    """Sent to the venue, which hasn't answered yet."""
    ACCEPTED = "ACCEPTED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCEL_PENDING = "CANCEL_PENDING"
    CANCELED = "CANCELED"
    REJECTED = "REJECTED"
    """Refused by the venue."""
    EXPIRED = "EXPIRED"
    UNKNOWN = "UNKNOWN"
    """The outcome isn't proven. Reconcile it; never send it again."""


_S = OrderState
_ENDS = frozenset({_S.FILLED, _S.CANCELED, _S.EXPIRED})
TRANSITIONS: dict[OrderState, frozenset[OrderState]] = {
    # INITIALIZED may skip SUBMITTED: the paper venue answers at once.
    _S.INITIALIZED: frozenset({_S.DENIED, _S.SUBMITTED, _S.ACCEPTED, _S.REJECTED, _S.UNKNOWN}),
    _S.SUBMITTED: frozenset({_S.ACCEPTED, _S.REJECTED, _S.UNKNOWN, _S.PARTIALLY_FILLED, _S.FILLED}),
    _S.ACCEPTED: _ENDS | {_S.PARTIALLY_FILLED, _S.CANCEL_PENDING, _S.REJECTED, _S.UNKNOWN},
    _S.PARTIALLY_FILLED: _ENDS | {_S.PARTIALLY_FILLED, _S.CANCEL_PENDING, _S.UNKNOWN},
    _S.CANCEL_PENDING: frozenset(
        {_S.CANCELED, _S.PARTIALLY_FILLED, _S.FILLED, _S.ACCEPTED, _S.UNKNOWN}
    ),
    # Through reconciliation only, which Order.apply enforces.
    _S.UNKNOWN: _ENDS | {_S.ACCEPTED, _S.PARTIALLY_FILLED, _S.REJECTED},
    _S.DENIED: frozenset(),
    _S.FILLED: frozenset(),
    _S.CANCELED: frozenset(),
    _S.REJECTED: frozenset(),
    _S.EXPIRED: frozenset(),
}
WORKING = frozenset({_S.ACCEPTED, _S.PARTIALLY_FILLED, _S.CANCEL_PENDING})
"""May still fill, so it counts towards what is committed."""
_EVENT_STATES: dict[str, OrderState] = {
    "OrderDenied": _S.DENIED,
    "OrderSubmitted": _S.SUBMITTED,
    "OrderAccepted": _S.ACCEPTED,
    "OrderRejected": _S.REJECTED,
    "OrderCancelRequested": _S.CANCEL_PENDING,
    "OrderCancelRejected": _S.ACCEPTED,
    "OrderCanceled": _S.CANCELED,
    "OrderExpired": _S.EXPIRED,
    "OrderUnknown": _S.UNKNOWN,
}
VIEW_STATUS: dict[OrderState, Status] = {
    _S.INITIALIZED: "OPEN",
    _S.DENIED: "REJECTED",
    _S.SUBMITTED: "OPEN",
    _S.ACCEPTED: "OPEN",
    _S.PARTIALLY_FILLED: "PARTIAL",
    _S.FILLED: "COMPLETE",
    _S.CANCEL_PENDING: "OPEN",
    _S.CANCELED: "CANCELLED",
    _S.REJECTED: "REJECTED",
    _S.EXPIRED: "CANCELLED",
    _S.UNKNOWN: "OPEN",
}


class IllegalTransition(RuntimeError):
    """An order was asked to move in a way the table doesn't list. Always a bug."""


class OverfillError(IllegalTransition):
    """A fill for more shares than the order still has open."""


class OrderTicket(ToolInput):
    """An order to simulate."""

    symbol: str = Field(min_length=1, max_length=32, description="Stock symbol.")
    side: Side = Field(description="BUY or SELL. Only shares already held can be sold.")
    quantity: int = Field(ge=1, le=10_000_000, description="Number of shares.")
    order_type: OrderType = Field(
        default="MARKET",
        description="Orders fill at a later session's close, never at one already known. In the "
        "app they last for one session. MARKET takes that close. LIMIT waits for price. SL waits "
        "for trigger_price, then acts as LIMIT. SL-M waits for trigger_price, then acts as MARKET.",
    )
    price: Rupees | None = Field(
        default=None,
        gt=0,
        le=10_000_000,
        max_digits=24,
        description="Limit price in the currency of the share, INR for an Indian one. Needed for "
        "LIMIT and SL, left out otherwise.",
    )
    trigger_price: Rupees | None = Field(
        default=None,
        gt=0,
        le=10_000_000,
        max_digits=24,
        description="Trigger price in the currency of the share, INR for an Indian one. Needed for "
        "SL and SL-M, left out otherwise.",
    )
    client_order_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        description="Optional id of your own. Sending the same id again returns the first order "
        "instead of placing another.",
    )

    @field_validator("quantity", "price", "trigger_price", mode="before")
    @classmethod
    def _not_a_bool(cls, value: object) -> object:
        """Pydantic reads JSON ``true`` as 1, which would buy one share."""
        if isinstance(value, bool):
            raise ValueError("must be a number")
        return value

    @model_validator(mode="after")
    def _prices_match_type(self) -> OrderTicket:
        for name, needed_by in (("price", ("LIMIT", "SL")), ("trigger_price", ("SL", "SL-M"))):
            given = getattr(self, name) is not None
            if given != (self.order_type in needed_by):
                verb = "doesn't take" if given else "needs"
                raise ValueError(f"a {self.order_type} order {verb} {name}")
        if self.price is not None and self.trigger_price is not None:
            wrong = (
                self.price < self.trigger_price
                if self.side == "BUY"
                else self.price > self.trigger_price
            )
            if wrong:
                word = "below" if self.side == "BUY" else "above"
                raise ValueError(f"a {self.side} SL order can't have price {word} trigger_price")
        return self


FillsIn = Literal["CLOSE", "DAY", "PRACTICE"]
"""``CLOSE``: at the close of a session. ``DAY``: at a trade while the market is open.
``PRACTICE``: at a made-up trade while the market is shut."""


class OrderView(BaseModel):
    id: str
    symbol: str
    currency: str = Field(default=RUPEES, description="Of the prices and the charges.")
    side: Side
    quantity: int
    filled_quantity: int
    order_type: OrderType
    price: Rupees | None
    trigger_price: Rupees | None
    status: Status
    state: OrderState | None = Field(
        default=None,
        description="The exact state behind status. Null only for an old order that a draft kept.",
    )
    average_price: Rupees | None
    charges: Rupees
    reason: str | None
    reason_code: str | None = None
    limits_version: int | None = None
    strategy_id: str | None = None
    placed_at: datetime
    filled_at: datetime | None = Field(
        default=None,
        description="When it last filled: the session close, or the moment of a fill during the "
        "day. Null when it hasn't filled, and on an order that filled before this was kept.",
    )
    fills_in: FillsIn | None = Field(
        default=None,
        description="Where it is tried next, or where it filled: at a session's CLOSE, at a trade "
        "during the DAY, or in a PRACTICE session of sample prices while the market is shut. "
        "Null on a refused order and on one from before this was kept.",
    )
    fills_on: date | None = Field(default=None, description="The day of that session.")
    synthetic: bool | None = None
    """True when its prices are made up. None when that isn't known, as on orders saved before
    this field existed."""


@dataclass(slots=True)
class Order:
    """The account's own record of an order. ``state`` changes only through :meth:`move`.

    :meth:`apply` leaves the order alone and returns a new one that also holds the event.
    :class:`~harness.paper.PaperAccount` changes its own orders in place, so theirs hold none.
    """

    id: str
    symbol: str
    side: Side
    quantity: int
    order_type: OrderType
    price: Decimal | None
    trigger_price: Decimal | None
    client_order_id: str | None
    strategy_id: str | None
    sector: str
    limits_version: int
    placed_at: datetime
    last_price: Decimal = field(compare=False)
    """The latest close this order has seen. Market data, so no event carries each change."""
    state: OrderState = OrderState.INITIALIZED
    triggered: bool = False
    filled_quantity: int = 0
    average_price: Decimal | None = None
    charges: Decimal = ZERO
    last_fill: int | None = None
    """Number of the ledger entry that last filled it."""
    filled_at: datetime | None = None
    """The session close it last filled at, or the moment of a fill during the day."""
    fills_in: FillsIn | None = None
    fills_on: date | None = None
    """The session it is tried in next, or the one it last filled in."""
    changed_at: datetime | None = None
    """When a person last changed it. It fills only at a price from after that."""
    reason: str | None = None
    reason_code: str | None = None
    events: tuple[DomainEvent, ...] = field(default=(), compare=False, repr=False)
    """Those applied, oldest first. Not in :meth:`to_state`: events are stored on their own."""

    @classmethod
    def create(
        cls,
        ticket: OrderTicket,
        *,
        order_id: str,
        account_id: str,
        event_id: str,
        sequence: int,
        at: datetime,
        limits_version: int,
        last_price: Decimal,
        sector: str = "",
        strategy_id: str | None = None,
    ) -> Order:
        """A new INITIALIZED order, holding its OrderInitialized event."""
        order = cls(
            id=order_id,
            symbol=ticket.symbol.strip().upper(),
            side=ticket.side,
            quantity=ticket.quantity,
            order_type=ticket.order_type,
            price=None if ticket.price is None else exact(ticket.price),
            trigger_price=None if ticket.trigger_price is None else exact(ticket.trigger_price),
            client_order_id=ticket.client_order_id,
            strategy_id=strategy_id,
            sector=sector,
            limits_version=limits_version,
            placed_at=at,
            last_price=last_price,
        )
        first = DomainEvent(
            id=event_id,
            sequence=sequence,
            type="OrderInitialized",
            at=at,
            account_id=account_id,
            payload={"order": order.to_state()},
        )
        return cls.from_events((first,))

    @classmethod
    def from_events(cls, events: Sequence[DomainEvent]) -> Order:
        """Rebuild an order. The first event carries the whole order in ``payload["order"]``.

        A paper account starts an order's history at OrderAccepted or OrderDenied.
        """
        starts = ("OrderInitialized", "OrderAccepted", "OrderDenied")
        if not events or events[0].type not in starts:
            raise ValueError(f"an order's history starts with one of {', '.join(starts)}")
        first = events[0]
        order = replace(
            cls.from_state(first.payload["order"]),
            state=OrderState.INITIALIZED,
            triggered=False,
            filled_quantity=0,
            average_price=None,
            charges=ZERO,
            last_fill=None,
            filled_at=None,
            changed_at=None,
            reason=None,
            reason_code=None,
        )
        if first.type == "OrderInitialized":
            order.events = (first,)
        else:
            order = order.apply(first)
        for event in events[1:]:
            order = order.apply(event)
        return order

    def apply(self, event: DomainEvent) -> Order:
        """The order after ``event``. This one is not changed, and a repeated id changes nothing.

        The order is named by ``payload["order"]["id"]`` or ``payload["order_id"]``. A fill is in
        ``payload["entry"]["fill"]``. An UNKNOWN order takes only events with
        ``payload["reconciled"]`` set to true.
        """
        # shortcut: searches every event, index them if one order gets thousands of fills
        if any(seen.id == event.id for seen in self.events):
            return self
        facts = event.payload.get("order", event.payload)
        order_id = facts.get("id") if "order" in event.payload else facts.get("order_id")
        if order_id != self.id:
            raise ValueError(f"event {event.id} isn't about order {self.id}")
        if self.state is OrderState.UNKNOWN and event.payload.get("reconciled") is not True:
            raise IllegalTransition(f"order {self.id} is UNKNOWN until it is reconciled")
        order = replace(self, events=(*self.events, event))
        if facts.get("fills_in") is not None:
            order.fills_in = facts["fills_in"]
            order.fills_on = date.fromisoformat(facts["fills_on"])
        filled = self.state in (OrderState.PARTIALLY_FILLED, OrderState.FILLED)
        if event.type == "OrderCancelRejected" and filled and self._cancel_unanswered():
            return order  # a fill overtook the cancel, so there is nothing to undo
        if event.type == "OrderFilled":
            entry = event.payload["entry"]
            done = entry["fill"]
            if done["order_id"] != self.id:
                raise ValueError(f"the fill in event {event.id} is for another order")
            price, charges = Decimal(done["price"]), Decimal(done["charges"])
            session = entry.get("session")
            day = None if session is None else date.fromisoformat(session)
            order.fill(done["quantity"], price, charges, entry.get("sequence"), day)
            if facts.get("fills_in") in ("DAY", "PRACTICE"):  # filled at a trade, not at the close
                order.filled_at = datetime.fromisoformat(entry["at"])
        elif event.type == "OrderTriggered":
            if not self.working:
                raise IllegalTransition(f"order {self.id} is {self.state} and can't trigger")
            order.triggered = True
        elif event.type == "OrderModified":
            if not self.working:
                raise IllegalTransition(f"order {self.id} is {self.state} and can't be changed")
            new = self.from_state(facts)
            order.quantity, order.price = new.quantity, new.price
            order.trigger_price, order.changed_at = new.trigger_price, new.changed_at
            order.limits_version = new.limits_version
        elif (to := _EVENT_STATES.get(event.type)) is None:
            raise ValueError(f"{event.type} doesn't change an order")
        else:
            # A late acknowledgement must not drop a pending cancel: only a refusal does.
            pending = self.state is OrderState.CANCEL_PENDING
            if event.type == ("OrderAccepted" if pending else "OrderCancelRejected"):
                raise IllegalTransition(f"order {self.id} can't take {event.type} now")
            unsettled = self.state in (OrderState.CANCEL_PENDING, OrderState.UNKNOWN)
            if to is OrderState.ACCEPTED and unsettled and self.filled_quantity:
                to = OrderState.PARTIALLY_FILLED
            order.move(to)
            if not TRANSITIONS[to]:
                order.reason, order.reason_code = facts.get("reason"), facts.get("reason_code")
        return order

    def _cancel_unanswered(self) -> bool:
        """Whether the venue still owes an answer to a cancel request."""
        answers = ("OrderCancelRequested", "OrderCancelRejected")
        last = next((e.type for e in reversed(self.events) if e.type in answers), None)
        return last == "OrderCancelRequested"

    def fill(
        self,
        quantity: int,
        price: Decimal,
        charges: Decimal,
        sequence: int | None,
        session: date | None = None,
    ) -> None:
        """Add one fill to this order, in place. ``sequence`` is its ledger entry's number."""
        sound = price.is_finite() and price > 0 and charges.is_finite() and charges >= 0
        if type(quantity) is not int or quantity <= 0 or not sound:
            raise ValueError(f"order {self.id} got a fill of {quantity} at {price}")
        if quantity > self.remaining:
            raise OverfillError(f"order {self.id} has {self.remaining} open, not {quantity}")
        average = price
        if self.average_price is not None:
            # Prices have few decimals, so rounding gives back the exact value filled so far.
            value = (self.average_price * self.filled_quantity).quantize(Decimal("1e-8"))
            average = (value + price * quantity) / (self.filled_quantity + quantity)
        self.move(OrderState.FILLED if quantity == self.remaining else OrderState.PARTIALLY_FILLED)
        self.filled_quantity += quantity
        self.average_price = average
        self.charges += charges
        self.last_fill = sequence
        self.filled_at = None if session is None else close_for(self.symbol, session)

    def is_for(self, ticket: OrderTicket) -> bool:
        """Whether ``ticket`` asks for this same order, whatever its id."""
        prices = [None if p is None else exact(p) for p in (ticket.price, ticket.trigger_price)]
        return (self.symbol, self.side, self.quantity, self.order_type) == (
            ticket.symbol.strip().upper(),
            ticket.side,
            ticket.quantity,
            ticket.order_type,
        ) and [self.price, self.trigger_price] == prices

    @property
    def asked_at(self) -> datetime:
        """When a person last decided on it as it is now."""
        return self.changed_at or self.placed_at

    @property
    def working(self) -> bool:
        return self.state in WORKING

    @property
    def remaining(self) -> int:
        return self.quantity - self.filled_quantity

    def move(self, to: OrderState) -> None:
        if to not in TRANSITIONS[self.state]:
            raise IllegalTransition(f"order {self.id} can't go from {self.state} to {to}")
        self.state = to

    def view(self, *, synthetic: bool | None = None) -> OrderView:
        return OrderView(
            id=self.id,
            symbol=self.symbol,
            currency=currency_of(self.symbol),
            side=self.side,
            quantity=self.quantity,
            filled_quantity=self.filled_quantity,
            order_type=self.order_type,
            price=self.price,
            trigger_price=self.trigger_price,
            status=VIEW_STATUS[self.state],
            state=self.state,
            average_price=self.average_price,
            charges=self.charges,
            reason=self.reason,
            reason_code=self.reason_code,
            limits_version=self.limits_version,
            strategy_id=self.strategy_id,
            placed_at=self.placed_at,
            filled_at=self.filled_at,
            fills_in=self.fills_in,
            fills_on=self.fills_on,
            synthetic=synthetic,
        )

    def to_state(self) -> dict[str, Any]:
        """Plain JSON. ``status`` is there for readers; only ``state`` is loaded back."""
        # Left out while unknown, so an order saved before this was kept stays as it was.
        extra = {} if self.filled_at is None else {"filled_at": self.filled_at.isoformat()}
        if self.fills_in is not None and self.fills_on is not None:
            extra |= {"fills_in": self.fills_in, "fills_on": self.fills_on.isoformat()}
        if self.changed_at is not None:
            extra["changed_at"] = self.changed_at.isoformat()
        return {
            **extra,
            "id": self.id,
            "symbol": self.symbol,
            "side": self.side,
            "quantity": self.quantity,
            "order_type": self.order_type,
            "price": _text(self.price),
            "trigger_price": _text(self.trigger_price),
            "client_order_id": self.client_order_id,
            "strategy_id": self.strategy_id,
            "sector": self.sector,
            "limits_version": self.limits_version,
            "placed_at": self.placed_at.isoformat(),
            "last_price": str(self.last_price),
            "state": self.state.value,
            "status": VIEW_STATUS[self.state],
            "triggered": self.triggered,
            "filled_quantity": self.filled_quantity,
            "average_price": _text(self.average_price),
            "charges": str(self.charges),
            "last_fill": self.last_fill,
            "reason": self.reason,
            "reason_code": self.reason_code,
        }

    @classmethod
    def from_state(cls, saved: dict[str, Any]) -> Order:
        filled_at, fills_on = saved.get("filled_at"), saved.get("fills_on")
        changed_at = saved.get("changed_at")
        return cls(
            **{
                **{k: v for k, v in saved.items() if k != "status"},
                "price": _decimal(saved["price"]),
                "trigger_price": _decimal(saved["trigger_price"]),
                "last_price": Decimal(saved["last_price"]),
                "average_price": _decimal(saved["average_price"]),
                "charges": Decimal(saved["charges"]),
                "placed_at": datetime.fromisoformat(saved["placed_at"]),
                "filled_at": None if filled_at is None else datetime.fromisoformat(filled_at),
                "fills_on": None if fills_on is None else date.fromisoformat(fills_on),
                "changed_at": None if changed_at is None else datetime.fromisoformat(changed_at),
                "state": OrderState(saved["state"]),
            }
        )


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _decimal(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)


__all__ = [
    "TRANSITIONS",
    "VIEW_STATUS",
    "WORKING",
    "IllegalTransition",
    "Order",
    "OrderState",
    "OrderTicket",
    "OrderType",
    "OrderView",
    "OverfillError",
    "Side",
    "Status",
]
