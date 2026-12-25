"""What happened to an account, as facts the caller can store.

The library saves nothing. Every state change adds events here, and the caller takes them with
``PaperAccount.drain_events()`` and writes them in the same transaction as the account, where they
serve as the outbox and the audit trail.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel, ConfigDict

EventType = Literal[
    "OrderInitialized",
    "OrderDenied",
    "OrderSubmitted",
    "OrderAccepted",
    "OrderRejected",
    "OrderModified",
    "OrderTriggered",
    "OrderFilled",
    "OrderCancelRequested",
    "OrderCancelRejected",
    "OrderCanceled",
    "OrderExpired",
    "OrderUnknown",
    "TradingStateChanged",
    "LimitsChanged",
    "SessionStarted",
    "StrategyPaused",
    "StrategyResumed",
    "LedgerCorrected",
    "BooksRebuilt",
    "SharesSplit",
    "AccountReset",
]


class DomainEvent(BaseModel):
    """One fact. ``sequence`` has no gaps within an account. Money in ``payload`` is a string."""

    model_config = ConfigDict(frozen=True)

    id: str
    sequence: int
    type: EventType
    at: datetime
    account_id: str
    payload: dict[str, Any]


def stable_id(account_id: str, kind: str, sequence: int) -> str:
    """The same account, kind and number always give the same id, so a replay is identical."""
    return str(uuid5(NAMESPACE_URL, f"trading-harness/{account_id}/{kind}/{sequence}"))


__all__ = ["DomainEvent", "EventType", "stable_id"]
