"""Orders: what a person asks for, what they see, and the only legal ways an order may move."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from harness.money import ZERO
from harness.tools import ToolInput

Side = Literal["BUY", "SELL"]
OrderType = Literal["MARKET", "LIMIT", "SL", "SL-M"]
Status = Literal["OPEN", "PARTIAL", "COMPLETE", "CANCELLED", "REJECTED"]


class OrderState(StrEnum):
    INITIALIZED = "INITIALIZED"
    DENIED = "DENIED"
    """Refused by our own checks. It never reached the market."""
    ACCEPTED = "ACCEPTED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELED = "CANCELED"
    REJECTED = "REJECTED"
    """Refused by the venue."""
    EXPIRED = "EXPIRED"
    UNKNOWN = "UNKNOWN"
    """The outcome isn't proven. Reconcile it; never send it again."""


_S = OrderState
_ENDS = frozenset({_S.FILLED, _S.CANCELED, _S.EXPIRED})
TRANSITIONS: dict[OrderState, frozenset[OrderState]] = {
    _S.INITIALIZED: frozenset({_S.DENIED, _S.ACCEPTED, _S.REJECTED, _S.UNKNOWN}),
    _S.ACCEPTED: _ENDS | {_S.PARTIALLY_FILLED, _S.REJECTED, _S.UNKNOWN},
    _S.PARTIALLY_FILLED: _ENDS | {_S.PARTIALLY_FILLED, _S.UNKNOWN},
    _S.UNKNOWN: _ENDS | {_S.ACCEPTED, _S.PARTIALLY_FILLED, _S.REJECTED},
    _S.DENIED: frozenset(),
    _S.FILLED: frozenset(),
    _S.CANCELED: frozenset(),
    _S.REJECTED: frozenset(),
    _S.EXPIRED: frozenset(),
}
WORKING = frozenset({_S.ACCEPTED, _S.PARTIALLY_FILLED})
VIEW_STATUS: dict[OrderState, Status] = {
    _S.INITIALIZED: "OPEN",
    _S.DENIED: "REJECTED",
    _S.ACCEPTED: "OPEN",
    _S.PARTIALLY_FILLED: "PARTIAL",
    _S.FILLED: "COMPLETE",
    _S.CANCELED: "CANCELLED",
    _S.REJECTED: "REJECTED",
    _S.EXPIRED: "CANCELLED",
    _S.UNKNOWN: "OPEN",
}


class IllegalTransition(RuntimeError):
    """An order was asked to move in a way the table doesn't list. Always a bug."""


class OrderTicket(ToolInput):
    """An order to simulate."""

    symbol: str = Field(min_length=1, max_length=32, description="Stock symbol.")
    side: Side = Field(description="BUY or SELL. Only shares already held can be sold.")
    quantity: int = Field(ge=1, le=10_000_000, description="Number of shares.")
    order_type: OrderType = Field(
        default="MARKET",
        description="Orders fill at a later session's close, never at one already known. MARKET "
        "takes that close. LIMIT waits for price. SL waits for trigger_price, then acts as "
        "LIMIT. SL-M waits for trigger_price, then acts as MARKET.",
    )
    price: float | None = Field(
        default=None,
        gt=0,
        le=10_000_000,
        allow_inf_nan=False,
        description="Limit price in INR. Needed for LIMIT and SL, left out otherwise.",
    )
    trigger_price: float | None = Field(
        default=None,
        gt=0,
        le=10_000_000,
        allow_inf_nan=False,
        description="Trigger price in INR. Needed for SL and SL-M, left out otherwise.",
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


class OrderView(BaseModel):
    id: str
    symbol: str
    side: Side
    quantity: int
    filled_quantity: int
    order_type: OrderType
    price: float | None
    trigger_price: float | None
    status: Status
    average_price: float | None
    charges: float
    reason: str | None
    reason_code: str | None = None
    limits_version: int | None = None
    strategy_id: str | None = None
    placed_at: datetime


@dataclass(slots=True)
class Order:
    """The account's own record of an order. ``state`` changes only through :meth:`move`."""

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
    last_price: Decimal
    """The latest close this order has seen."""
    state: OrderState = OrderState.INITIALIZED
    triggered: bool = False
    filled_quantity: int = 0
    average_price: Decimal | None = None
    charges: Decimal = ZERO
    last_fill: int | None = None
    """Number of the ledger entry that last filled it."""
    reason: str | None = None
    reason_code: str | None = None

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

    def view(self) -> OrderView:
        return OrderView(
            id=self.id,
            symbol=self.symbol,
            side=self.side,
            quantity=self.quantity,
            filled_quantity=self.filled_quantity,
            order_type=self.order_type,
            price=_float(self.price),
            trigger_price=_float(self.trigger_price),
            status=VIEW_STATUS[self.state],
            average_price=_float(self.average_price),
            charges=float(self.charges),
            reason=self.reason,
            reason_code=self.reason_code,
            limits_version=self.limits_version,
            strategy_id=self.strategy_id,
            placed_at=self.placed_at,
        )

    def to_state(self) -> dict[str, Any]:
        """Plain JSON. ``status`` is there for readers; only ``state`` is loaded back."""
        return {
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
        return cls(
            **{
                **{k: v for k, v in saved.items() if k != "status"},
                "price": _decimal(saved["price"]),
                "trigger_price": _decimal(saved["trigger_price"]),
                "last_price": Decimal(saved["last_price"]),
                "average_price": _decimal(saved["average_price"]),
                "charges": Decimal(saved["charges"]),
                "placed_at": datetime.fromisoformat(saved["placed_at"]),
                "state": OrderState(saved["state"]),
            }
        )


def _float(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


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
    "Side",
    "Status",
]
