"""When the cash market is open, and what each moment of the day is.

Holidays, special sessions and settlement holidays come from
``data/calendar/<exchange>_<year>.toml``, one file per exchange and year, each naming its circular.
A year with a file uses that file alone. An NSE year without one falls back to
``harness.calendar``, and a year with no list there either raises ``CalendarGap``. To add a year,
add its file; a list that can't be checked stays out.

``MarketCalendar(exchange="BSE")`` answers only for years with a BSE file. The default NSE calendar
is what the rest of the package uses for both exchanges.

The US exchanges have their files in ``data/calendar_us/``, with days that close early. Their hours
are in New York time, which moves with summer time while India's never does. A year without a file
always raises ``CalendarGap``. While the US market is closed by setting, asking for its calendar
is an error. Trading before and after hours is left out.

The closing auction started on 3 August 2026: NSE/CMTR/75479 (30 July 2026).
"""

from __future__ import annotations

import tomllib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any

from harness.calendar import IST, CalendarGap, SessionCalendar
from harness.domain import us_market_open
from harness.markets import US_MARKETS
from oq_core.calendar import MUHURAT_SESSIONS

CALENDAR_VERSION = "2026-12-22"
CLOSING_AUCTION_FROM = date(2026, 8, 3)

PRE_OPEN = time(9, 0)
OPEN = time(9, 15)
CLOSE = time(15, 30)
AUCTION_CONTINUOUS_CLOSE = time(15, 15)
AUCTION_END = time(15, 35)

EXCHANGES = ("NSE", "BSE")
_FIELDS: Mapping[str, type] = {
    "exchange": str,
    "year": int,
    "source_title": str,
    "circular_no": str,
    "circular_date": date,
    "checked_on": date,
    "holidays": list,
    "special_sessions": list,
    "settlement_holidays": list,
}


@dataclass(frozen=True, slots=True)
class YearCalendar:
    """One exchange's year, as its circulars give it. Holidays map each date to its name."""

    exchange: str
    year: int
    source_title: str
    circular_no: str
    circular_date: date
    checked_on: date
    holidays: Mapping[date, str]
    special_sessions: Mapping[date, tuple[time, time]]
    settlement_holidays: Mapping[date, str] | None
    """None when no official list could be opened. Unknown, not empty."""
    short_days: Mapping[date, time] = field(default_factory=dict)
    """When the exchange closes on days it closes early. US exchanges only."""


def _load_year(path: Path) -> YearCalendar:
    """Read one file. Raises ``ValueError`` naming the file on anything doubtful."""

    def need(ok: bool, problem: str) -> None:
        if not ok:
            raise ValueError(f"{path.name}: {problem}")

    def typed(row: Mapping[str, Any], fields: Mapping[str, type]) -> None:
        need(row.keys() <= fields.keys(), f"unknown fields {sorted(row.keys() - fields.keys())}")
        for name, kind in fields.items():
            # Exact types: a datetime is a date and True is an int, and neither belongs here.
            need(type(row.get(name)) is kind, f"{name} is missing or not a {kind.__name__}")
            need(kind is not str or bool(row[name].strip()), f"{name} is empty")

    def by_date(name: str, extra: Mapping[str, type]) -> dict[date, dict[str, Any]]:
        rows: dict[date, dict[str, Any]] = {}
        for row in raw[name]:
            need(type(row) is dict, f"{name} must hold tables")
            typed(row, {"date": date, "name": str, **extra})
            day = row["date"]
            need(day.year == raw["year"], f"{name}: {day} is not in {raw['year']}")
            need(day not in rows, f"{name}: {day} is listed twice")
            rows[day] = row
        return rows

    def holidays(name: str) -> dict[date, str]:
        rows = by_date(name, {})
        for day in rows:
            need(day.weekday() < 5, f"{name}: {day} is on a weekend")
        return {day: row["name"] for day, row in rows.items()}

    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    has_settlement = "settlement_holidays" in raw
    american = US_MARKETS.get(str(raw.get("exchange")))
    fields = {k: v for k, v in _FIELDS.items() if has_settlement or k != "settlement_holidays"}
    typed(raw, fields if american is None else {**fields, "short_days": list})
    need(
        american is not None or raw["exchange"] in EXCHANGES, f"unknown exchange {raw['exchange']}"
    )
    need(
        path.name == f"{raw['exchange'].lower()}_{raw['year']}.toml",
        f"exchange {raw['exchange']} and year {raw['year']} don't match the file name",
    )
    need(raw["checked_on"] >= raw["circular_date"], "checked_on is before circular_date")

    shut = holidays("holidays")
    special: dict[date, tuple[time, time]] = {}
    for day, row in by_date("special_sessions", {"open": time, "close": time}).items():
        need(day.weekday() >= 5 or day in shut, f"special session {day} is a normal trading day")
        need(row["open"] < row["close"], f"special session {day} opens after it closes")
        special[day] = (row["open"], row["close"])
    short: dict[date, time] = {}
    if american is not None:
        for day, row in by_date("short_days", {"close": time}).items():
            need(day.weekday() < 5 and day not in shut, f"short day {day} is not a trading day")
            need(
                american.opens < row["close"] < american.closes,
                f"short day {day} doesn't close early",
            )
            short[day] = row["close"]
    return YearCalendar(
        **{k: raw[k] for k in list(_FIELDS)[:6]},
        holidays=shut,
        special_sessions=special,
        settlement_holidays=holidays("settlement_holidays") if has_settlement else None,
        short_days=short,
    )


def load_calendars(folder: Path) -> dict[tuple[str, int], YearCalendar]:
    """Every ``<exchange>_<year>.toml`` in ``folder``, by exchange and year."""
    years = (_load_year(path) for path in sorted(folder.glob("*.toml")))
    return {(year.exchange, year.year): year for year in years}


CALENDARS: Mapping[tuple[str, int], YearCalendar] = load_calendars(
    Path(__file__).parent / "data" / "calendar"
)
US_CALENDARS: Mapping[tuple[str, int], YearCalendar] = load_calendars(
    Path(__file__).parent / "data" / "calendar_us"
)
"""Apart from ``CALENDARS``, which everything Indian reads."""
_ALL_CALENDARS = {**CALENDARS, **US_CALENDARS}


def _holidays(exchange: str) -> dict[int, frozenset[date]]:
    return {y: frozenset(c.holidays) for (e, y), c in _ALL_CALENDARS.items() if e == exchange}


def _special(exchange: str) -> dict[date, tuple[time, time]]:
    return {
        day: hours
        for (e, _), c in _ALL_CALENDARS.items()
        if e == exchange
        for day, hours in c.special_sessions.items()
    }


EXTRA_HOLIDAYS: Mapping[int, frozenset[date]] = _holidays("NSE")
# NSE's (open, close) on days outside the weekday calendar: muhurat, budget and test sessions.
SPECIAL: Mapping[date, tuple[time, time]] = {
    **{
        m.session_date: (m.open_time, m.close_time)
        for m in MUHURAT_SESSIONS
        if m.session_date.year not in EXTRA_HOLIDAYS
    },
    **_special("NSE"),
}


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
        self.base = base or SessionCalendar(_holidays(exchange))
        self._special = SPECIAL if exchange == "NSE" else _special(exchange)

    def covers(self, day: date) -> bool:
        """True when there is a holiday list for the year of ``day``."""
        # harness.calendar's own lists are NSE's, so they can't answer for another exchange.
        listed = self.exchange == "NSE" or (self.exchange, day.year) in _ALL_CALENDARS
        return listed and self.base.covers(day.year)

    def is_trading_day(self, day: date) -> bool:
        if not self.covers(day):
            raise CalendarGap(
                f"There is no {self.exchange} holiday list for {day.year}, "
                "so trading days can't be worked out."
            )
        return day in self._special or self.base.is_session(day)

    def is_settlement_day(self, day: date) -> bool:
        """True when trades can settle on ``day``. Weekends never settle, even with a session."""
        year = _ALL_CALENDARS.get((self.exchange, day.year))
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
            short = _ALL_CALENDARS[self.exchange, day.year].short_days.get(day)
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
