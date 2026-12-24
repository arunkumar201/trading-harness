"""Sample prices during the day, as a paper account takes them to fill its waiting orders."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class OpenSession:
    """A session whose trades can fill orders now."""

    day: date
    practice: bool = False
    """The market is shut, and these are made-up trades on the last trading day."""


@dataclass(frozen=True, slots=True)
class Trade:
    price: Decimal
    at: datetime
    """When it was made, by the clock of the account and not by that of the feed."""


__all__ = ["OpenSession", "Trade"]
