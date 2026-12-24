"""Are the loaded NSE prices fit to rank stocks by? Names what is missing or looks wrong."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import cast

import numpy as np
import pandas as pd

from harness_market.history import StoredHistory
from harness_market.session import IST, MarketCalendar

JUMP_PCT = 20.0
"""The widest daily circuit band. A bonus smaller than 1 for 4 moves a price less than this."""
_FILE_AFTER = timedelta(hours=3)
"""NSE puts a day's file out in the evening, some hours after the close."""


@dataclass(frozen=True, slots=True)
class Gap:
    """Sessions without a price of this stock, between two that have one."""

    symbol: str
    first: date
    last: date
    sessions: int


@dataclass(frozen=True, slots=True)
class Jump:
    """A close too far from the last one, after the loaded splits and bonuses."""

    symbol: str
    day: date
    since: date
    move_pct: float


@dataclass(frozen=True, slots=True)
class PriceCheck:
    first: date
    last: date
    missing_days: list[date]
    """Sessions with no price of any stock: their file was not loaded."""
    unchecked_years: list[int]
    """No holiday list, so missing days can't be told from holidays."""
    gaps: list[Gap]
    """Only sessions whose file is loaded count."""
    jumps: list[Jump]
    unnamed: list[str]
    without_sector: list[str]
    stopped: list[str]
    """No price in the newest session: delisted, renamed, suspended or moved out of EQ."""

    @property
    def problems(self) -> int:
        """Sectors and stopped stocks don't count: both are normal."""
        return len(self.missing_days) + len(self.gaps) + len(self.jumps) + len(self.unnamed)


def check_prices(
    provider: StoredHistory,
    *,
    calendar: MarketCalendar | None = None,
    now: datetime | None = None,
) -> PriceCheck:
    calendar, now = calendar or MarketCalendar(), (now or datetime.now(IST)).astimezone(IST)
    provider.last_session()  # says so when nothing is stored
    symbols = provider.every_symbol()
    frame = provider.panel(symbols)["close"]
    close = frame.to_numpy(dtype=float)
    days = [day.date() for day in cast("pd.DatetimeIndex", frame.index)]

    gaps: list[Gap] = []
    jumps: list[Jump] = []
    stopped: list[str] = []
    for symbol, column in zip(symbols, close.T, strict=True):
        at = np.flatnonzero(np.isfinite(column))
        if at[-1] < len(days) - 1:
            stopped.append(symbol)
        for i in np.flatnonzero(np.diff(at) > 1):
            before, after = int(at[i]), int(at[i + 1])
            gaps.append(Gap(symbol, days[before + 1], days[after - 1], after - before - 1))
        moves = (column[at][1:] / column[at][:-1] - 1.0) * 100.0
        for i in np.flatnonzero(np.abs(moves) > JUMP_PCT):
            jumps.append(Jump(symbol, days[at[i + 1]], days[at[i]], float(moves[i])))

    missing, unchecked = _missing_days(set(days), calendar, now)
    listed = provider.instruments()
    return PriceCheck(
        first=days[0],
        last=days[-1],
        missing_days=missing,
        unchecked_years=unchecked,
        gaps=gaps,
        jumps=jumps,
        unnamed=[i.symbol for i in listed if not i.name],
        without_sector=[i.symbol for i in listed if not i.sector],
        stopped=stopped,
    )


def _missing_days(
    loaded: set[date], calendar: MarketCalendar, now: datetime
) -> tuple[list[date], list[int]]:
    first, today = min(loaded), now.date()
    missing: list[date] = []
    unchecked: list[int] = []
    for year in range(first.year, today.year + 1):
        start, end = max(first, date(year, 1, 1)), min(today, date(year, 12, 31))
        if not calendar.covers(start):
            unchecked.append(year)
            continue
        due = (d for d in calendar.sessions(start, end) if calendar.finished(d, now - _FILE_AFTER))
        missing += [day for day in due if day not in loaded]
    return missing, unchecked


__all__ = ["JUMP_PCT", "Gap", "Jump", "PriceCheck", "check_prices"]
