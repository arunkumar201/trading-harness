"""Turns an ``AsOfView`` from ``packages/market`` into this package's ``MarketData``.

Import this module only where ``harness_market`` is installed. The rest of this package does not
need it.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime

import pandas as pd
from harness.domain import Coverage
from harness_market import AsOfView, InstrumentId, MarketCalendar, TimeBar
from harness_market.corporate_actions import adjust
from harness_market.session import IST

from .data import BAR_COLUMNS, DELISTING_COLUMNS, MEMBER_COLUMNS, DataQualityError, MarketData
from .types import DataKind


def market_data(
    view: AsOfView,
    index: str,
    start: date,
    *,
    calendar: MarketCalendar | None = None,
    include_dividends: bool = False,
) -> MarketData:
    """What was known at ``view.at`` about the members of ``index`` since ``start``.

    Prices are adjusted for the corporate actions known then. The universe counts as point in time
    only when the index list was complete on every session.
    """
    calendar = calendar or MarketCalendar()
    today = view.at.astimezone(IST).date()
    sessions = list(calendar.sessions(start, today))
    members, whole = _members(view, index, sessions)
    names = sorted({name for name, _, _ in members})
    if not names:
        raise DataQualityError(f"no list of the members of {index} was known at {view.at}")
    rows = []
    raw: dict[InstrumentId, list[TimeBar]] = {name: [] for name in names}
    for bar in view.bars(names, start, today):
        raw[bar.instrument].append(bar)
    for name in names:
        for bar in adjust(raw[name], view.actions, view.at, include_dividends).bars:
            day = bar.start.astimezone(IST).date()
            prices = (float(p) for p in (bar.open, bar.high, bar.low, bar.close))
            rows.append((str(name), day, *prices, float(bar.volume)))
    return MarketData(
        bars=pd.DataFrame(rows, columns=list(BAR_COLUMNS)),
        members=pd.DataFrame(members, columns=list(MEMBER_COLUMNS)),
        delistings=pd.DataFrame(
            [found for name in names if (found := _delisting(view, name, start))],
            columns=list(DELISTING_COLUMNS),
        ),
        kind=DataKind.SAMPLE if view.synthetic else DataKind.REAL,
        source=f"{index} as known at {view.at.isoformat()}",
        point_in_time_universe=whole,
        calendar=pd.DatetimeIndex(pd.to_datetime(sessions)),
    )


def closing_times(calendar: MarketCalendar) -> Callable[[date], datetime]:
    """When each session's prices are final, evening sessions included."""

    def closed_at(day: date) -> datetime:
        session = calendar.session(day, closing_auction=True)
        if session is None:
            raise ValueError(f"{day} is not a trading day")
        return session.auction_end or session.close

    return closed_at


def _members(
    view: AsOfView, index: str, sessions: list[date]
) -> tuple[list[tuple[InstrumentId, date, date | None]], bool]:
    """One row per unbroken stay, and whether the list was complete on every session."""
    stays, open_since, whole = [], dict[InstrumentId, date](), True
    for before, day in zip([None, *sessions], sessions, strict=False):
        answer = view.index_members(index, day)
        whole &= answer.coverage is Coverage.COMPLETE
        now = {InstrumentId(name) for name in answer.members}
        for name in open_since.keys() - now:
            stays.append((name, open_since.pop(name), before))
        for name in now - open_since.keys():
            open_since[name] = day
    stays += [(name, since, None) for name, since in open_since.items()]
    return stays, whole and bool(sessions)


def _delisting(view: AsOfView, name: InstrumentId, start: date) -> tuple[str, date, float] | None:
    """The end of a stock's last record. What holders were paid is not in the instrument list."""
    own = [
        v for v in view.master.versions if (v.exchange, v.symbol) == (name.exchange, name.symbol)
    ]
    if not own:
        return None
    last = max(own, key=lambda v: v.valid_from)
    if last.valid_to is None:
        return None
    for other in view.master.versions:
        same = (other.exchange, other.instrument_uid) == (last.exchange, last.instrument_uid)
        if same and other.valid_from > last.valid_to:
            # A rename would look like a delisting with a heavy loss.
            raise DataQualityError(
                f"{name} was renamed to {other.symbol} on {other.valid_from}. Joining the prices "
                "of both symbols is not supported yet"
            )
    return (str(name), last.valid_to, float("nan"))
