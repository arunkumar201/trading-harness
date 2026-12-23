"""Times carry a zone. They are stored in UTC and shown in Asia/Kolkata."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator

Clock = Callable[[], datetime]
"""Returns the current time, with a zone."""


def as_utc(at: datetime) -> datetime:
    """The same instant in UTC. A time without a zone raises ``ValueError``."""
    if at.utcoffset() is None:
        raise ValueError(f"A time needs a time zone, and {at.isoformat()} has none.")
    return at.astimezone(UTC)


UtcTime = Annotated[datetime, AfterValidator(as_utc)]
"""For model fields."""

__all__ = ["Clock", "UtcTime", "as_utc"]
