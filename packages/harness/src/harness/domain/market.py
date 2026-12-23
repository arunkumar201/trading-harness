"""Instruments, where data came from, quotes, bars and index members."""

from __future__ import annotations

from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from harness.domain.clock import UtcTime
from harness.domain.ids import InstrumentId
from harness.domain.money import Price, Quantity


class Instrument(BaseModel):
    symbol: str
    name: str
    sector: str
    exchange: str = "NSE"
    isin: str | None = None


class DataMeta(BaseModel):
    """Where prices came from. ``issues`` holds plain sentences about anything doubtful."""

    source: str
    as_of: date | None
    adjusted: bool
    synthetic: bool
    issues: list[str] = Field(default_factory=list)


class Quality(StrEnum):
    """How far a price can be trusted right now."""

    OK = "ok"
    STALE = "stale"
    SUSPECT = "suspect"
    SIMULATED = "simulated"


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Quote(_Record):
    """The newest price of one instrument."""

    instrument_id: InstrumentId
    last: Price
    exchange_ts: UtcTime
    received_ts: UtcTime
    sequence: int = Field(ge=0)
    provider: str = Field(min_length=1)
    quality: Quality


class Bar(_Record):
    """Prices over one period. ``start`` is when the period opens."""

    instrument_id: InstrumentId
    interval: str = Field(min_length=1)
    """``1m``, ``5m``, ``1d`` and so on."""
    start: UtcTime
    open: Price
    high: Price
    low: Price
    close: Price
    volume: Quantity
    provider: str = Field(min_length=1)


class Coverage(StrEnum):
    """How much of an index's history is known for a day."""

    COMPLETE = "complete"
    PARTIAL = "partial"
    """Some members are known, but the list may miss some or hold one that has left."""
    NONE = "none"


class IndexMembers(_Record):
    """Who was in an index on ``on``, as known at ``known_at``."""

    index: str
    on: date
    known_at: UtcTime
    members: tuple[InstrumentId, ...]
    coverage: Coverage
    first_covered: date | None
    """The first day with a complete list, or None."""
    sources: tuple[str, ...]


__all__ = [
    "Bar",
    "Coverage",
    "DataMeta",
    "IndexMembers",
    "Instrument",
    "Quality",
    "Quote",
]
