"""What moves through the service: ticks in, quotes and bars out. Prices are ``Decimal``."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from harness_market.ids import InstrumentId
from harness_market.session import Phase

_PLACES = Decimal("0.0001")


def price(value: Decimal | float | int | str) -> Decimal:
    """A price from outside, held to four places. Raises ``ValueError`` on nonsense."""
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
        if not number.is_finite():
            raise ValueError(f"Not a price: {value!r}")
        return number.quantize(_PLACES)
    except InvalidOperation:
        raise ValueError(f"Not a price: {value!r}") from None


class Flag(StrEnum):
    SYNTHETIC = "synthetic"
    """Made-up or sample data."""
    GAP = "gap"
    """The feed lost some of this period."""
    LATE = "late"
    CORRECTED = "corrected"
    """A closed bar that changed afterwards."""
    PRICE_JUMP = "price_jump"
    """Far from the previous close. Real, a split, or a bad tick."""
    AUCTION = "auction"
    """From the closing auction, not continuous trading."""
    OFF_TICK = "off_tick"
    """Not a multiple of the stock's tick size."""


@dataclass(frozen=True, slots=True)
class Tick:
    """One trade or price update, already in our names."""

    instrument: InstrumentId
    price: Decimal
    quantity: int
    exchange_ts: datetime
    received_ts: datetime
    source: str
    seq: int | None = None
    """The provider's sequence or trade number. Without it, identical ticks count as repeats."""
    synthetic: bool = False

    def __post_init__(self) -> None:
        if self.exchange_ts.utcoffset() is None or self.received_ts.utcoffset() is None:
            raise ValueError("Tick times must carry a time zone.")


@dataclass(frozen=True, slots=True)
class TimeBar:
    """Prices over one period. ``start`` is when the period opens."""

    instrument: InstrumentId
    interval: str
    """``1m``, ``5m``, ``1d`` and so on."""
    start: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    source: str
    revision: int = 0
    flags: frozenset[Flag] = field(default_factory=frozenset)

    def as_json(self) -> dict[str, Any]:
        return {
            "instrument": self.instrument,
            "interval": self.interval,
            "start": self.start.isoformat(),
            "open": str(self.open),
            "high": str(self.high),
            "low": str(self.low),
            "close": str(self.close),
            "volume": self.volume,
            "source": self.source,
            "revision": self.revision,
            "flags": sorted(self.flags),
        }


@dataclass(frozen=True, slots=True)
class Quote:
    """The newest price of one instrument."""

    instrument: InstrumentId
    price: Decimal
    exchange_ts: datetime
    received_ts: datetime
    phase: Phase
    source: str
    day_volume: int
    """Shares seen by this service today. Short of the exchange's figure after a late start."""
    prev_close: Decimal | None = None
    flags: frozenset[Flag] = field(default_factory=frozenset)

    def age_seconds(self, now: datetime) -> float:
        return (now - self.exchange_ts).total_seconds()

    def as_json(self) -> dict[str, Any]:
        return {
            "instrument": self.instrument,
            "price": str(self.price),
            "exchange_ts": self.exchange_ts.isoformat(),
            "received_ts": self.received_ts.isoformat(),
            "phase": self.phase.value,
            "source": self.source,
            "day_volume": self.day_volume,
            "prev_close": None if self.prev_close is None else str(self.prev_close),
            "flags": sorted(self.flags),
        }
