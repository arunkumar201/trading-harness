"""When NSE's cash market is open, and what each moment of the day is.

The holiday list and weekend rule come from ``harness.calendar``. This module adds what that
calendar lacks: the 2026 list, the closing auction that started on 3 August 2026, and the Diwali
muhurat and Union Budget sessions. A year with no official list raises ``CalendarGap``.

BSE is treated as sharing these dates and hours. Check BSE's own circulars before relying on that.

Sources, read on 22 December 2026:
* NSE/CMTR/71775 (12 December 2025): holidays for 2026.
* NSE/CMTR/72260 (12 January 2026): 15 January 2026 added.
* NSE/CMTR/75479 (30 July 2026): closing auction session live from 3 August 2026.
* NSE/CMTR/76941 (19 October 2026): muhurat session on 8 November 2026.
* Budget day sessions on 1 February 2025 and 2026: news reports of the NSE circulars.
NSE had not published a 2027 list that could be found on that date.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import StrEnum

from harness.calendar import IST, CalendarGap, SessionCalendar
from oq_core.calendar import MUHURAT_SESSIONS

CALENDAR_VERSION = "2026-12-22"
CLOSING_AUCTION_FROM = date(2026, 8, 3)

PRE_OPEN = time(9, 0)
OPEN = time(9, 15)
CLOSE = time(15, 30)
AUCTION_CONTINUOUS_CLOSE = time(15, 15)
AUCTION_END = time(15, 35)

_HOLIDAYS_2026 = (
    "01-15 01-26 03-03 03-26 03-31 04-03 04-14 05-01 05-28 06-26 09-14 10-02 10-20 11-10 "
    "11-24 12-25"
)
EXTRA_HOLIDAYS: Mapping[int, frozenset[date]] = {
    2026: frozenset(date.fromisoformat(f"2026-{day}") for day in _HOLIDAYS_2026.split()),
}
# (open, close) on days outside the weekday calendar: Diwali muhurat and Union Budget days.
SPECIAL: Mapping[date, tuple[time, time]] = {
    **{m.session_date: (m.open_time, m.close_time) for m in MUHURAT_SESSIONS},
    date(2025, 2, 1): (OPEN, CLOSE),
    date(2026, 2, 1): (OPEN, CLOSE),
    date(2026, 11, 8): (time(14, 20), CLOSE),
}


class Phase(StrEnum):
    PRE_OPEN = "pre_open"
    CONTINUOUS = "continuous"
    CLOSING_AUCTION = "closing_auction"
    CLOSED = "closed"


@dataclass(frozen=True, slots=True)
class Session:
    """One day's trading hours for one instrument. Times carry the IST zone."""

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
    """``closing_auction`` differs by instrument: only stocks in the auction stop at 15:15."""

    def __init__(self, base: SessionCalendar | None = None) -> None:
        self.base = base or SessionCalendar(EXTRA_HOLIDAYS)

    def is_trading_day(self, day: date) -> bool:
        return day in SPECIAL or self.base.is_session(day)

    def session(self, day: date, *, closing_auction: bool = False) -> Session | None:
        """Hours on ``day``, or None when the market is shut. Raises ``CalendarGap``."""

        def at(moment: time) -> datetime:
            return datetime.combine(day, moment, IST)

        auction = closing_auction and day >= CLOSING_AUCTION_FROM
        special = SPECIAL.get(day)
        if special is not None:
            opens, closes = special
            pre_open = at(PRE_OPEN) if opens == OPEN else None
        elif self.base.is_session(day):
            opens, closes, pre_open = OPEN, CLOSE, at(PRE_OPEN)
        else:
            return None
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
        except CalendarGap:  # no list for that year: a past weekday is the best we know
            return day.weekday() < 5 and day < now.astimezone(IST).date()
        return session is not None and now >= (session.auction_end or session.close)

    def sessions(self, start: date, end: date) -> Iterator[date]:
        day = start
        while day <= end:
            if self.is_trading_day(day):
                yield day
            day += timedelta(days=1)


__all__ = [
    "CALENDAR_VERSION",
    "CLOSING_AUCTION_FROM",
    "EXTRA_HOLIDAYS",
    "IST",
    "SPECIAL",
    "CalendarGap",
    "MarketCalendar",
    "Phase",
    "Session",
]
