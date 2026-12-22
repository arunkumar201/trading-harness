"""Checks that daily bars look right before anyone relies on them."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import TYPE_CHECKING, Literal

import numpy as np
from pydantic import BaseModel

from harness.calendar import SessionCalendar

if TYPE_CHECKING:
    from harness.market import Bar

IssueKind = Literal["missing_session", "bad_ohlc", "zero_volume", "stale", "jump"]


class QualityIssue(BaseModel):
    kind: IssueKind
    date: date
    detail: str


def check_bars(
    bars: Sequence[Bar],
    calendar: SessionCalendar | None = None,
    *,
    as_of: date | None = None,
    stale_after: int = 5,
    jump_pct: float = 20.0,
) -> list[QualityIssue]:
    """Return every problem found, oldest first.

    ``stale`` means the close has not moved for ``stale_after`` bars, or the last bar is older than
    ``as_of``. ``jump`` means a close-to-close move above ``jump_pct``, which is often a split that
    wasn't adjusted. Missing sessions are only checked when a ``calendar`` is given; a year it has
    no holiday list for is reported once instead of being guessed.
    """
    if not bars:
        return []
    days = [bar.date for bar in bars]
    ohlc = np.array([(b.open, b.high, b.low, b.close) for b in bars], dtype=float)
    open_, high, low, close = ohlc.T
    volume = np.array([b.volume for b in bars])
    issues: list[QualityIssue] = []

    def add(kind: IssueKind, day: date, detail: str) -> None:
        issues.append(QualityIssue(kind=kind, date=day, detail=detail))

    good = np.isfinite(ohlc).all(axis=1) & (ohlc > 0).all(axis=1)
    good &= (high >= np.maximum(open_, close)) & (low <= np.minimum(open_, close))
    for i in np.flatnonzero(~good):
        add("bad_ohlc", days[i], "Open, high, low and close don't fit together.")
    for i in np.flatnonzero(volume <= 0):
        add("zero_volume", days[i], "No shares traded.")

    with np.errstate(divide="ignore", invalid="ignore"):
        move = (close[1:] / close[:-1] - 1.0) * 100.0
    for i in np.flatnonzero(np.isfinite(move) & (np.abs(move) > jump_pct)):
        add("jump", days[i + 1], f"Close moved {move[i]:+.1f}% in one session.")

    # Runs of equal closes: starts are where the close changed.
    starts = np.flatnonzero(np.r_[True, close[1:] != close[:-1]])
    lengths = np.diff(np.r_[starts, len(close)])
    for start, length in zip(starts, lengths, strict=True):
        if length >= stale_after:
            add("stale", days[start + length - 1], f"Close has not moved for {length} sessions.")
    if as_of is not None and days[-1] < as_of:
        add("stale", days[-1], f"The last bar is from {days[-1]}, before {as_of}.")

    if calendar is not None:
        _check_sessions(days, calendar, add)
    return sorted(issues, key=lambda issue: issue.date)


def _check_sessions(days: list[date], calendar: SessionCalendar, add: _Add) -> None:
    present = set(days)
    for year in range(days[0].year, days[-1].year + 1):
        first = max(days[0], date(year, 1, 1))
        if not calendar.covers(year):
            add("missing_session", first, f"Not checked for {year}: no NSE holiday list.")
            continue
        for day in calendar.sessions(first, min(days[-1], date(year, 12, 31))):
            if day not in present:
                add("missing_session", day, "No bar for this session.")


if TYPE_CHECKING:
    from collections.abc import Callable

    _Add = Callable[[IssueKind, date, str], None]

__all__ = ["IssueKind", "QualityIssue", "check_bars"]
