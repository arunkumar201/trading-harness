"""Exchange sessions.

``TradingCalendar`` is the interface this package needs. ``SessionCalendar`` implements it from
data the caller supplies. It holds no built-in holiday list, because a wrong list would raise or
hide alerts silently; the exchange publishes a new list each year.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from .clock import IST

_ONE_DAY = timedelta(days=1)
_SEARCH_LIMIT_DAYS = 400


class CalendarError(ValueError):
    """The calendar can't answer, for example outside the dates its holiday list covers."""


@dataclass(frozen=True, slots=True)
class Session:
    day: date
    open: datetime
    close: datetime

    def contains(self, at: datetime) -> bool:
        """True from the open up to and including the close (the closing print counts)."""
        return self.open <= at <= self.close


class TradingCalendar(Protocol):
    def local_date(self, at: datetime) -> date: ...

    def session(self, day: date) -> Session | None:
        """The session on ``day``, or None on a weekend or holiday."""
        ...

    def add_sessions(self, day: date, count: int) -> date:
        """The ``count``-th session day after ``day`` (count >= 1)."""
        ...

    def sessions_between(self, start: date, end: date) -> int:
        """Number of session days in (start, end]."""
        ...

    def covers(self, day: date) -> bool:
        """True when the holiday list is known to be complete for ``day``."""
        ...


class SessionCalendar:
    """Weekday sessions minus holidays, plus special sessions (such as Muhurat trading)."""

    def __init__(
        self,
        *,
        holidays: Iterable[date] = (),
        special_sessions: Mapping[date, tuple[time, time]] | None = None,
        covered_years: Iterable[int] = (),
        open_time: time = time(9, 15),
        close_time: time = time(15, 30),
        tz: ZoneInfo = IST,
    ) -> None:
        self._holidays = frozenset(holidays)
        self._special = dict(special_sessions or {})
        self._covered_years = frozenset(covered_years)
        self._open = open_time
        self._close = close_time
        self._tz = tz
        self._cache: dict[date, Session | None] = {}

    def local_date(self, at: datetime) -> date:
        return at.astimezone(self._tz).date()

    def covers(self, day: date) -> bool:
        return day.year in self._covered_years

    def session(self, day: date) -> Session | None:
        if day in self._cache:
            return self._cache[day]
        found = self._build(day)
        self._cache[day] = found
        return found

    def _build(self, day: date) -> Session | None:
        special = self._special.get(day)
        if special is not None:
            opens, closes = special
        elif day.weekday() >= 5 or day in self._holidays:
            return None
        else:
            opens, closes = self._open, self._close
        return Session(
            day=day,
            open=datetime.combine(day, opens, self._tz).astimezone(UTC),
            close=datetime.combine(day, closes, self._tz).astimezone(UTC),
        )

    def add_sessions(self, day: date, count: int) -> date:
        if count < 1:
            raise CalendarError("count must be at least 1")
        current, left = day, count
        for _ in range(_SEARCH_LIMIT_DAYS + 2 * count):
            current += _ONE_DAY
            if self.session(current) is not None:
                left -= 1
                if left == 0:
                    return current
        raise CalendarError(f"no {count} sessions found after {day}")

    def sessions_between(self, start: date, end: date) -> int:
        if end < start:
            raise CalendarError("end is before start")
        days = (end - start).days
        return sum(self.session(start + _ONE_DAY * i) is not None for i in range(1, days + 1))
