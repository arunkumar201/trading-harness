"""The interfaces other packages implement. They speak only ``harness.domain`` types."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from datetime import date, datetime
from typing import Protocol

from harness.domain import (
    Bar,
    ChargeableTrade,
    ChargeBreakdown,
    IndexMembers,
    Instrument,
    InstrumentId,
    Quote,
)


class TradingSession(Protocol):
    """One day's trading hours. ``open`` and ``close`` carry a zone."""

    @property
    def day(self) -> date: ...

    @property
    def open(self) -> datetime: ...

    @property
    def close(self) -> datetime: ...


class TradingCalendar(Protocol):
    def session(self, day: date, /) -> TradingSession | None:
        """Hours on ``day``, or None when the market is shut."""
        ...

    def add_sessions(self, day: date, count: int, /) -> date:
        """The ``count``-th trading day after ``day``."""
        ...

    def covers(self, day: date, /) -> bool:
        """True when the holiday list for ``day`` is known."""
        ...


class ChargeSchedule(Protocol):
    def charges(self, trade: ChargeableTrade, /) -> ChargeBreakdown: ...


class InstrumentSource(Protocol):
    def instruments(self) -> Sequence[Instrument]: ...


class IndexSource(Protocol):
    def index_members(self, index: str, on: date, known_at: datetime, /) -> IndexMembers:
        """An index nobody has a list for gives no members and the coverage NONE."""
        ...


class HistorySource(Protocol):
    name: str
    synthetic: bool
    adjusted: bool
    """True when the prices already include splits and dividends."""

    def daily(
        self, instruments: Sequence[InstrumentId], start: date, end: date, /
    ) -> Sequence[Bar]:
        """``1d`` bars, both dates included. Instruments with no data are left out."""
        ...


class QuoteSource(Protocol):
    name: str
    synthetic: bool

    def stream(self, instruments: Sequence[InstrumentId], /) -> AsyncIterator[Quote]: ...


__all__ = [
    "ChargeSchedule",
    "HistorySource",
    "IndexSource",
    "InstrumentSource",
    "QuoteSource",
    "TradingCalendar",
    "TradingSession",
]
