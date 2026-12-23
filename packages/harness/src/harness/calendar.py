"""NSE sessions, without guessing.

The copied ``oq_core`` calendar treats every weekday after 2025 as open because it has no holiday
list for those years. This one refuses to answer for a year it has no list for.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from oq_core.calendar import HOLIDAYS_BY_YEAR, NSE_CLOSE, NSE_OPEN

from harness.tools import ToolError

IST = ZoneInfo("Asia/Kolkata")
CLOSE_PRICE_FROM = time(15, 0)
"""NSE works the closing price out from trades from this time on, so it is partly known."""
CLOSE_PRICE_WINDOW = timedelta(minutes=30)
"""The same on a day with other hours: the last half hour before the close."""


# NSE circulars CMTR/71775 (12 December 2025) and CMTR/72260 (15 January 2026 added). The copied
# oq_core list stops at 2025.
_HOLIDAYS_2026 = (
    "01-15 01-26 03-03 03-26 03-31 04-03 04-14 05-01 05-28 06-26 09-14 10-02 10-20 11-10 "
    "11-24 12-25"
)
# NSE circular CMTR/78111 (22 December 2026). The 29 October muhurat session doesn't count.
_HOLIDAYS_2027 = "01-26 03-10 03-22 03-26 04-14 04-15 04-19 05-17 06-16 10-29"
LISTED_HOLIDAYS: Mapping[int, frozenset[date]] = {
    **HOLIDAYS_BY_YEAR,
    **{
        year: frozenset(date.fromisoformat(f"{year}-{day}") for day in days.split())
        for year, days in ((2026, _HOLIDAYS_2026), (2027, _HOLIDAYS_2027))
    },
}


def open_of(session: date) -> datetime:
    """When that session opened, in UTC."""
    return datetime.combine(session, NSE_OPEN, tzinfo=IST).astimezone(UTC)


def close_of(session: date) -> datetime:
    """When that session closed, in UTC."""
    return datetime.combine(session, NSE_CLOSE, tzinfo=IST).astimezone(UTC)


class CalendarGap(ToolError):
    """Raised when a date falls in a year with no NSE holiday list."""


class SessionCalendar:
    """Which days NSE's normal cash session runs (Diwali muhurat-only days don't count).

    ``extra_holidays`` adds or replaces the list for a year. ``assume_weekdays`` treats every
    weekday of an unlisted year as a session; it is meant for made-up data only.
    """

    def __init__(
        self,
        extra_holidays: Mapping[int, frozenset[date]] | None = None,
        *,
        assume_weekdays: bool = False,
    ) -> None:
        self._holidays: dict[int, frozenset[date]] = {**LISTED_HOLIDAYS, **(extra_holidays or {})}
        self.assume_weekdays = assume_weekdays

    def covers(self, year: int) -> bool:
        """True if this calendar can answer for ``year``."""
        return self.assume_weekdays or year in self._holidays

    def is_session(self, day: date) -> bool:
        if not self.covers(day.year):
            raise CalendarGap(
                f"There is no NSE holiday list for {day.year}, so trading days can't be worked out."
            )
        return day.weekday() < 5 and day not in self._holidays.get(day.year, frozenset())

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
        """The latest session whose close (15:30 IST) has passed. ``now`` must carry a time zone."""
        local = self._local(now)
        if local.time() >= NSE_CLOSE and self.is_session(local.date()):
            return local.date()
        return self.previous_session(local.date())

    def is_market_open(self, now: datetime | None = None) -> bool:
        local = self._local(now)
        return self.is_session(local.date()) and bool(NSE_OPEN <= local.time() < NSE_CLOSE)

    @staticmethod
    def _local(now: datetime | None) -> datetime:
        if now is None:
            return datetime.now(IST)
        if now.tzinfo is None:
            raise ValueError("now must carry a time zone")
        return now.astimezone(IST)


__all__ = ["IST", "CalendarGap", "SessionCalendar", "close_of"]
