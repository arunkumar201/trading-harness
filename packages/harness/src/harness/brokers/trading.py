"""Placing and cancelling orders at a broker.

This is kept apart from reading on purpose. A :class:`~harness.brokers.Broker` is what the chat, the
goals and the MCP server get, and it can't change anything. A :class:`Trader` is given only to the
order service in the API, where a person confirms each order.

Only one kind of order exists: a limit order for whole shares, for delivery, good for the day.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from harness.orders import Side

Exchange = Literal["NSE", "BSE", "US"]
Status = Literal["open", "filled", "cancelled", "rejected", "unknown"]
"""``open`` also covers a part fill; ``filled_quantity`` says how much."""


class LiveOrder(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    symbol: str = Field(min_length=1, max_length=32, pattern=r"^[A-Z0-9][A-Z0-9&.-]*$")
    exchange: Exchange
    side: Side
    quantity: int = Field(ge=1, le=100_000, strict=True)
    price: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    client_order_id: str = Field(pattern=r"^[A-Za-z0-9]{8,20}$")
    """Ours. It goes to the broker, so that a lost answer can be looked up."""


class BrokerOrder(BaseModel):
    """An order as the broker tells it."""

    order_id: str
    client_order_id: str | None = None
    symbol: str
    side: Side
    quantity: int
    filled_quantity: int = 0
    price: Decimal | None = None
    status: Status
    broker_status: str = ""
    """The broker's own word for it."""


class Trader(Protocol):
    """Orders at one broker. ``token`` is the one its :class:`~harness.brokers.Broker` made."""

    id: str
    """The same as its broker's."""
    demo: bool
    """The broker's demo or paper account: no real money."""
    exchanges: tuple[Exchange, ...]

    async def place(self, token: str, order: LiveOrder) -> str:
        """Send it once and give the broker's order id. Raises ``Rejected`` when the broker said no
        and ``OutcomeUnknown`` when it may or may not have it."""
        ...

    async def cancel(self, token: str, order_id: str) -> None: ...

    async def orders(self, token: str) -> list[BrokerOrder]:
        """Today's, or those the broker still keeps."""
        ...

    async def find(self, token: str, client_order_id: str) -> BrokerOrder | None:
        """The order sent with this id, or None when the broker has none."""
        ...
