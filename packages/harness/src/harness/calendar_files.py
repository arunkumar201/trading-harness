"""What the exchanges' circulars say about each year: holidays, special sessions, settlement.

This is the only holiday list in the app. It comes from ``data/calendar/<exchange>_<year>.toml``,
one file per exchange and year, each naming its circular. To add a year, add its file; a list that
can't be checked stays out.

The US exchanges have theirs in ``data/calendar_us/``, with the days that close early. They stay
apart in ``US_CALENDARS``, so nothing that reads ``CALENDARS`` can meet one.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, time
from pathlib import Path
from typing import Any

from harness.markets import US_MARKETS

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
ALL_CALENDARS: Mapping[tuple[str, int], YearCalendar] = {**CALENDARS, **US_CALENDARS}


def holidays_of(exchange: str) -> dict[int, frozenset[date]]:
    """The days ``exchange`` has no normal session, by year."""
    return {y: frozenset(c.holidays) for (e, y), c in ALL_CALENDARS.items() if e == exchange}


def special_sessions_of(exchange: str) -> dict[date, tuple[time, time]]:
    """(open, close) on days outside the weekday calendar: muhurat, budget and test sessions."""
    return {
        day: hours
        for (e, _), c in ALL_CALENDARS.items()
        if e == exchange
        for day, hours in c.special_sessions.items()
    }
