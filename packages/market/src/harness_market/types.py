"""What moves through the service: ticks in, quotes and bars out. Prices are ``Decimal``."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from harness.domain import Quality as Quality  # also imported from here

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
    SUSPECT = "suspect"
    """Odd enough to check: see ``harness_market.quality.QualityRules``."""
    DERIVED = "derived"
    """A daily bar built from minutes. The exchange's daily file always replaces it."""
    FEED_RESET = "feed_reset"
    """The provider's day volume fell, so volume here may be wrong."""


@dataclass(frozen=True, slots=True)
class FeedEvent:
    """The whole feed changed state."""

    kind: str
    """``feed.stale`` or ``feed.recovered``."""
    at: datetime
    stale: int
    active: int

    def as_json(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "at": self.at.isoformat(),
            "stale": self.stale,
            "active": self.active,
        }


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
    day_volume: int | None = None
    """The exchange's volume so far today, where the provider sends it."""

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

    def __post_init__(self) -> None:
        if self.start.utcoffset() is None:
            raise ValueError("Bar times must carry a time zone.")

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
    """The provider's figure where it sends one, else the shares this service saw today."""
    prev_close: Decimal | None = None
    flags: frozenset[Flag] = field(default_factory=frozenset)
    seq: int = 0
    """Goes up by one for each accepted price of this instrument."""
    quality: Quality = Quality.OK
    """As published. ``MarketFeed.quality`` also knows when it has since gone stale."""
    day_open: Decimal | None = None
    """The first price of today's trading that this service saw. None before the open."""
    day_high: Decimal | None = None
    day_low: Decimal | None = None

    def __post_init__(self) -> None:
        if self.exchange_ts.utcoffset() is None or self.received_ts.utcoffset() is None:
            raise ValueError("Quote times must carry a time zone.")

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
            "seq": self.seq,
            "quality": self.quality.value,
            "day_open": None if self.day_open is None else str(self.day_open),
            "day_high": None if self.day_high is None else str(self.day_high),
            "day_low": None if self.day_low is None else str(self.day_low),
        }

    @classmethod
    def from_json(cls, row: dict[str, Any]) -> Quote:
        """The opposite of ``as_json``. Raises ``KeyError``, ``TypeError`` or ``ValueError``."""

        def maybe(name: str) -> Decimal | None:
            return None if row[name] is None else price(row[name])

        return cls(
            instrument=InstrumentId(row["instrument"]),
            price=price(row["price"]),
            exchange_ts=datetime.fromisoformat(row["exchange_ts"]),
            received_ts=datetime.fromisoformat(row["received_ts"]),
            phase=Phase(row["phase"]),
            source=str(row["source"]),
            day_volume=int(row["day_volume"]),
            prev_close=maybe("prev_close"),
            flags=frozenset(Flag(flag) for flag in row["flags"]),
            seq=int(row["seq"]),
            quality=Quality(row["quality"]),
            day_open=maybe("day_open"),
            day_high=maybe("day_high"),
            day_low=maybe("day_low"),
        )
