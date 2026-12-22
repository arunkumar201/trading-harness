"""The notification type and the one interface every channel implements."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

Severity = Literal["info", "warning", "critical"]


@dataclass(frozen=True, slots=True)
class Notification:
    notification_id: str
    kind: str
    """``alert``, ``thesis`` or ``system``."""
    title: str
    body: str
    """Plain text. It may quote news headlines, so a channel must never treat it as markup."""
    severity: Severity
    instrument_id: str | None
    ref_id: str | None
    """Id of the firing or forecast behind it."""
    is_sample: bool
    created_at: datetime


class ChannelError(Exception):
    """A send failed. ``retryable`` is False when trying again can't help (a bad key, say)."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


class Channel(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def enabled(self) -> bool:
        """False until its settings are complete and it is switched on."""
        ...

    async def send(self, notification: Notification) -> None:
        """Deliver, or raise ``ChannelError``. May be called twice for one notification."""
        ...
