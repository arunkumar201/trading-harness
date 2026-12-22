"""Builds bars from accepted quotes, aligned to the session open.

A bar is used only when it can be trusted. If the feed went quiet before the bar ended, its close
isn't known, so the bar is dropped. If quotes were missing for longer than a bar, the volume that
arrives afterwards belongs to several bars, so that bar's volume is unknown.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from ..calendar import Session
from ..types import Quote
from .rules import Interval

_MAX_QUIET = timedelta(minutes=5)


@dataclass(frozen=True, slots=True)
class Bar:
    start: datetime
    close: Decimal
    volume: int | None
    """None when it isn't known."""


class BarBuilder:
    def __init__(self, interval: Interval) -> None:
        self._length = None if interval.seconds is None else timedelta(seconds=interval.seconds)
        self._session: Session | None = None
        self.start: datetime | None = None
        """Start of the open bar, or None when no bar is open."""
        self._end: datetime | None = None
        self._last_at: datetime | None = None
        self._close = Decimal(0)
        self._day_volume: int | None = None
        self.volume: int | None = None
        """Volume of the open bar so far."""

    def add(self, quote: Quote, session: Session) -> Bar | None:
        """Take in one quote. Returns the bar that it closed, if that one is usable."""
        at = quote.exchange_ts
        start, end = self._bounds(at, session)
        closed: Bar | None = None
        new_session = self._session is None or self._session.day != session.day
        if start != self.start:
            if self.start is not None and start > self.start:
                closed = self._finish()
            elif self._end is not None and start < self._end and not new_session:
                return None  # Its bar was already closed by the timer.
            self.start, self._end = start, end
            self.volume = 0
        self._count_volume(quote, session, new_session)
        self._session, self._last_at, self._close = session, at, quote.price
        return closed

    def close_if_over(self, now: datetime, grace: timedelta) -> Bar | None:
        """Close the open bar once its time has passed, without waiting for another quote."""
        if self.start is None or self._end is None or now < self._end + grace:
            return None
        return self._finish()

    def _bounds(self, at: datetime, session: Session) -> tuple[datetime, datetime]:
        if self._length is None:
            return session.open, session.close
        index = (at - session.open) // self._length
        if at == session.close and (at - session.open) % self._length == timedelta(0):
            index -= 1  # The closing print belongs to the last bar.
        start = session.open + index * self._length
        return start, min(start + self._length, session.close)

    def _count_volume(self, quote: Quote, session: Session, new_session: bool) -> None:
        now, before = quote.day_volume, self._day_volume
        self._day_volume = now
        if self.volume is None:
            return
        at = quote.exchange_ts
        if now is None:
            self.volume = None
        elif new_session or before is None or self._last_at is None:
            # The day's total is this bar's volume only in the first bar of the day.
            self.volume = now if self.start == session.open else None
        elif now < before or (self._length is not None and at - self._last_at > self._length):
            self.volume = None
        else:
            self.volume += now - before

    def _finish(self) -> Bar | None:
        start, end, last = self.start, self._end, self._last_at
        self.start = None
        if start is None or end is None or last is None:
            return None
        quiet = _MAX_QUIET if self._length is None else min(self._length / 2, _MAX_QUIET)
        if end - last > quiet:
            return None
        return Bar(start, self._close, self.volume)
