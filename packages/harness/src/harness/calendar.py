"""NSE sessions, without guessing.

The days come from the checked files of ``harness.calendar_files``. The copied ``oq_core`` calendar
has wrong days in 2023 and 2024 and treats every weekday after 2025 as open. This one refuses to
answer for a year it has no list for.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from oq_core.calendar import HOLIDAYS_BY_YEAR, NSE_CLOSE, NSE_OPEN

from harness.calendar_files import US_CALENDARS, holidays_of, special_sessions_of
from harness.markets import market_abroad
from harness.tools import ToolError

IST = ZoneInfo("Asia/Kolkata")
CLOSE_PRICE_FROM = time(15, 0)
"""NSE works the closing price out from trades from this time on, so it is partly known."""
CLOSE_PRICE_WINDOW = timedelta(minutes=30)
"""The same on a day with other hours: the last half hour before the close."""

LISTED_HOLIDAYS: Mapping[int, frozenset[date]] = holidays_of("NSE")
SPECIAL_SESSIONS: Mapping[date, tuple[time, time]] = special_sessions_of("NSE")
_USUAL = (NSE_OPEN, NSE_CLOSE)


def open_of(session: date) -> datetime:
    """When that session opened, in UTC."""
    return datetime.combine(
        session, SPECIAL_SESSIONS.get(session, _USUAL)[0], tzinfo=IST
    ).astimezone(UTC)


def close_of(session: date) -> datetime:
    """When that session closed, in UTC."""
    return datetime.combine(
        session, SPECIAL_SESSIONS.get(session, _USUAL)[1], tzinfo=IST
    ).astimezone(UTC)


def close_for(symbol: str, session: date) -> datetime:
    """When that session closed on the exchange of ``symbol``, in UTC."""
    market = market_abroad(symbol)
    if market is None:
        return close_of(session)
    year = US_CALENDARS.get((market.code, session.year))
    early = None if year is None else year.short_days.get(session)
    return datetime.combine(session, early or market.closes, market.time_zone).astimezone(UTC)


class CalendarGap(ToolError):
    """Raised when a date falls in a year with no NSE holiday list."""


class SessionCalendar:
    """Which days NSE's cash market trades, muhurat and other special sessions included.

    ``extra_holidays`` adds or replaces the list for a year. ``assume_weekdays`` treats every
    weekday of an unlisted year as a session; it is meant for made-up data only.
    ``special_sessions`` holds the (open, close) of days that trade although they are a weekend or
    a holiday.
    """

    def __init__(
        self,
        extra_holidays: Mapping[int, frozenset[date]] | None = None,
        *,
        assume_weekdays: bool = False,
        special_sessions: Mapping[date, tuple[time, time]] = SPECIAL_SESSIONS,
    ) -> None:
        self._holidays: dict[int, frozenset[date]] = {**LISTED_HOLIDAYS, **(extra_holidays or {})}
        self._special = special_sessions
        self.assume_weekdays = assume_weekdays

    def covers(self, year: int) -> bool:
        """True if this calendar can answer for ``year``."""
        return self.assume_weekdays or year in self._holidays

    def is_session(self, day: date) -> bool:
        if not self.covers(day.year):
            raise CalendarGap(
                f"There is no NSE holiday list for {day.year}, so trading days can't be worked out."
            )
        if day in self._special:
            return True
        return day.weekday() < 5 and day not in self._holidays.get(day.year, frozenset())

    def _hours(self, day: date) -> tuple[time, time]:
        return self._special.get(day, _USUAL)

    def next_session(self, day: date) -> date:
        """First session after ``day``."""
        return self._step(day, 1)

    def previous_session(self, day: date) -> date:
        """Last session before ``day``."""
        return self._step(day, -1)

    def _step(self, day: date, step: int) -> date:
        day += timedelta(days=step)
        while not self.is_session(day):
            day += timedelta(days=step)
        return day

    def sessions(self, start: date, end: date) -> Iterator[date]:
        """Sessions from ``start`` to ``end``, both included."""
        day = start
        while day <= end:
            if self.is_session(day):
                yield day
            day += timedelta(days=1)

    def session_count(self, start: date, end: date) -> int:
        return sum(1 for _ in self.sessions(start, end))

    def last_completed_session(self, now: datetime | None = None) -> date:
        """The latest session whose close has passed. ``now`` must carry a time zone."""
        local = self._local(now)
        if self.is_session(local.date()) and local.time() >= self._hours(local.date())[1]:
            return local.date()
        return self.previous_session(local.date())

    def is_market_open(self, now: datetime | None = None) -> bool:
        local = self._local(now)
        opens, closes = self._hours(local.date())
        return self.is_session(local.date()) and opens <= local.time() < closes

    @staticmethod
    def _local(now: datetime | None) -> datetime:
        if now is None:
            return datetime.now(IST)
        if now.tzinfo is None:
            raise ValueError("now must carry a time zone")
        return now.astimezone(IST)


def sample_calendar() -> SessionCalendar:
    """The days that made-up prices are made for. Never use it for real ones.

    It keeps the days the sample began with, errors included: another day in the past would change
    every made-up price after it.
    """
    return SessionCalendar(
        {2022: frozenset(), **HOLIDAYS_BY_YEAR}, assume_weekdays=True, special_sessions={}
    )


__all__ = [
    "IST",
    "LISTED_HOLIDAYS",
    "SPECIAL_SESSIONS",
    "CalendarGap",
    "SessionCalendar",
    "close_for",
    "close_of",
    "open_of",
    "sample_calendar",
]
