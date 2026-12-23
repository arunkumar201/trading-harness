"""The two things a provider can do. A new service is a new class with these methods."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from datetime import date
from typing import Protocol

from harness_market.ids import InstrumentId
from harness_market.types import Tick, TimeBar


class HistorySource(Protocol):
    name: str
    synthetic: bool
    adjusted: bool
    """True when the prices already include splits and dividends."""

    def daily(self, instruments: Sequence[InstrumentId], start: date, end: date) -> list[TimeBar]:
        """``1d`` bars, both dates included. Instruments with no data are left out."""
        ...


class TickSource(Protocol):
    name: str
    synthetic: bool

    def stream(self, instruments: Sequence[InstrumentId]) -> AsyncIterator[Tick]:
        """Live ticks until the source ends or fails. The feed then calls this again.

        Each call subscribes anew. Where the provider can send a snapshot, ask for it and yield it
        first: the feed refuses the prices it already had.
        """
        ...
