"""What the core asks of a place that fills orders, and what it hears back.

These are the venue's reports. The core turns each into its own event, adding what only the core
knows: the charges, the ledger entry and the sequence number.
"""

from __future__ import annotations

from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

from harness.domain import Price, Quantity, Quote, UtcTime
from harness.execution.rules import BlockReason
from harness.orders import Order


class _Report(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    order_id: str
    at: UtcTime


class OrderTriggered(_Report):
    """The trigger price traded, so an SL or SL-M order is now a limit or market order."""

    type: Literal["OrderTriggered"] = "OrderTriggered"


class OrderFilled(_Report):
    """Some or all of the shares that were still open."""

    type: Literal["OrderFilled"] = "OrderFilled"
    fill_id: str
    """The id the ledger uses, so that booking the same fill twice changes nothing."""
    quantity: Quantity
    price: Price


class OrderExpired(_Report):
    """The session ended. Shares filled before that stay filled."""

    type: Literal["OrderExpired"] = "OrderExpired"


class BlockedFill(_Report):
    """A trade could have filled this order, or more of it, but a market rule stopped it.

    Not an ``ExecutionEvent``, because the order doesn't change. For counts in a report.
    """

    reason: BlockReason


ExecutionEvent = OrderTriggered | OrderFilled | OrderExpired


class ExecutionAdapter(Protocol):
    def submit(self, order: Order) -> None:
        """Take an order that passed every check. The same id again does nothing."""
        ...

    def cancel(self, order_id: str) -> None:
        """Drop a waiting order. ``LookupError`` if none has this id, as after its last fill."""
        ...

    def on_quote(self, quote: Quote, quantity: Quantity | None = None) -> list[ExecutionEvent]:
        """What this trade did to the waiting orders. ``quantity`` is how many shares traded."""
        ...


__all__ = [
    "BlockedFill",
    "ExecutionAdapter",
    "ExecutionEvent",
    "OrderExpired",
    "OrderFilled",
    "OrderTriggered",
]
