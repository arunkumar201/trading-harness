"""When the cash market is open, and what each moment of the day is.

Holidays, special sessions and settlement holidays come from the files of
``harness.calendar_files``, as they do for ``harness.calendar``. A year without a file raises
``CalendarGap``.

``MarketCalendar(exchange="BSE")`` answers only for years with a BSE file. The default NSE calendar
is what the rest of the package uses for both exchanges.

The US exchanges' hours are in New York time, which moves with summer time while India's never does.
Some of their days close early. A year without a file always raises ``CalendarGap``. While the US
market is closed by setting, asking for its calendar is an error. Trading before and after hours is
left out.

The closing auction started on 3 August 2026: NSE/CMTR/75479 (30 July 2026).
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import StrEnum

from harness.calendar import (
    IST,
    LISTED_HOLIDAYS,
    SPECIAL_SESSIONS,
    CalendarGap,
    SessionCalendar,
)
from harness.calendar_files import (
    ALL_CALENDARS,
    CALENDARS,
    EXCHANGES,
    US_CALENDARS,
    YearCalendar,
    holidays_of,
    load_calendars,
    special_sessions_of,
)
from harness.domain import us_market_open
from harness.markets import US_MARKETS

CALENDAR_VERSION = "2026-12-22"
CLOSING_AUCTION_FROM = date(2026, 8, 3)

PRE_OPEN = time(9, 0)
OPEN = time(9, 15)
CLOSE = time(15, 30)
AUCTION_CONTINUOUS_CLOSE = time(15, 15)
AUCTION_END = time(15, 35)

EXTRA_HOLIDAYS: Mapping[int, frozenset[date]] = LISTED_HOLIDAYS
SPECIAL: Mapping[date, tuple[time, time]] = SPECIAL_SESSIONS


class Phase(StrEnum):
    PRE_OPEN = "pre_open"
    CONTINUOUS = "continuous"
    CLOSING_AUCTION = "closing_auction"
    CLOSED = "closed"


@dataclass(frozen=True, slots=True)
class Session:
    """One day's trading hours for one instrument. Times carry the exchange's zone."""

    day: date
    open: datetime
    close: datetime
    """End of continuous trading."""
    auction_end: datetime | None
    """Set only for instruments in the closing auction: the auction fixes their closing price."""
    pre_open: datetime | None = None

    def phase(self, at: datetime) -> Phase:
        if self.open <= at < self.close or (self.auction_end is None and at == self.close):
            return Phase.CONTINUOUS
        if self.auction_end is not None and self.close <= at <= self.auction_end:
            return Phase.CLOSING_AUCTION
        if self.pre_open is not None and self.pre_open <= at < self.open:
            return Phase.PRE_OPEN
        return Phase.CLOSED


class MarketCalendar:
    """``closing_auction`` differs by instrument: only stocks in the auction stop at 15:15.

    A trading day is any day with a session, so muhurat and budget sessions count.
    """

    def __init__(self, base: SessionCalendar | None = None, *, exchange: str = "NSE") -> None:
        self._american = US_MARKETS.get(exchange) if us_market_open() else None
        if self._american is None and exchange not in EXCHANGES:
            raise ValueError(f"Unknown exchange {exchange}")
        self.exchange = exchange
        self.time_zone = IST if self._american is None else self._american.time_zone
        self._special = special_sessions_of(exchange)
        self.base = base or SessionCalendar(holidays_of(exchange), special_sessions=self._special)

    def covers(self, day: date) -> bool:
        """True when there is a holiday list for the year of ``day``."""
        # harness.calendar's own lists are NSE's, so they can't answer for another exchange.
        listed = self.exchange == "NSE" or (self.exchange, day.year) in ALL_CALENDARS
        return listed and self.base.covers(day.year)

    def is_trading_day(self, day: date) -> bool:
        if not self.covers(day):
            raise CalendarGap(
                f"There is no {self.exchange} holiday list for {day.year}, "
                "so trading days can't be worked out."
            )
        return day in self._special or self.base.is_session(day)

    def holiday(self, day: date) -> str | None:
        """The name of the holiday on ``day``, if its list has one."""
        year = ALL_CALENDARS.get((self.exchange, day.year))
        return None if year is None else year.holidays.get(day)

    def is_settlement_day(self, day: date) -> bool:
        """True when trades can settle on ``day``. Weekends never settle, even with a session."""
        year = ALL_CALENDARS.get((self.exchange, day.year))
        if year is None or year.settlement_holidays is None:
            raise CalendarGap(
                f"There is no {self.exchange} settlement holiday list for {day.year}."
            )
        return day.weekday() < 5 and day not in year.settlement_holidays

    def session(self, day: date, *, closing_auction: bool = False) -> Session | None:
        """Hours on ``day``, or None when the market is shut. Raises ``CalendarGap``."""

        def at(moment: time) -> datetime:
            return datetime.combine(day, moment, self.time_zone)

        auction = closing_auction and day >= CLOSING_AUCTION_FROM
        if not self.is_trading_day(day):
            return None
        if self._american is not None:
            short = ALL_CALENDARS[self.exchange, day.year].short_days.get(day)
            return Session(
                day=day,
                open=at(self._american.opens),
                close=at(short or self._american.closes),
                auction_end=None,
            )
        special = self._special.get(day)
        if special is not None:
            opens, closes = special
            pre_open = at(PRE_OPEN) if opens == OPEN else None
        else:
            opens, closes, pre_open = OPEN, CLOSE, at(PRE_OPEN)
        return Session(
            day=day,
            open=at(opens),
            close=at(AUCTION_CONTINUOUS_CLOSE if auction else closes),
            auction_end=at(AUCTION_END) if auction else None,
            pre_open=pre_open,
        )

    def finished(self, day: date, now: datetime) -> bool:
        """True when ``day`` had trading and it is over, so its daily bar is final."""
        try:
            session = self.session(day, closing_auction=True)
        except CalendarGap:
            if self._american is not None:
                raise
            # No list for that year: a past weekday is the best we know.
            return day.weekday() < 5 and day < now.astimezone(IST).date()
        return session is not None and now >= (session.auction_end or session.close)

    def sessions(self, start: date, end: date) -> Iterator[date]:
        day = start
        while day <= end:
            if self.is_trading_day(day):
                yield day
            day += timedelta(days=1)

    def sessions_between(self, start: date, end: date) -> int:
        """How many trading days there are from ``start`` to ``end``, both included."""
        return sum(1 for _ in self.sessions(start, end))

    def add_sessions(self, day: date, n: int) -> date:
        """The ``n``-th trading day after ``day``, or before it when ``n`` is negative.

        ``day`` itself may be shut. With ``n`` 0 it must be a trading day.
        """
        if n == 0 and not self.is_trading_day(day):
            raise ValueError(f"{day} is not a trading day")
        step = timedelta(days=1 if n > 0 else -1)
        left = abs(n)
        while left:
            day += step
            left -= self.is_trading_day(day)
        return day


__all__ = [
    "CALENDARS",
    "CALENDAR_VERSION",
    "CLOSING_AUCTION_FROM",
    "EXCHANGES",
    "EXTRA_HOLIDAYS",
    "IST",
    "SPECIAL",
    "US_CALENDARS",
    "CalendarGap",
    "MarketCalendar",
    "Phase",
    "Session",
    "YearCalendar",
    "load_calendars",
]
