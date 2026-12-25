"""Turn the wide price panel used by ``packages/harness`` into this package's ``MarketData``."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date

import numpy as np
import pandas as pd

from .data import DELISTING_COLUMNS, DataQualityError, MarketData
from .types import DataKind

FIELDS = ("open", "high", "low", "close", "volume")


def _indian_dates(frame: pd.DataFrame) -> pd.DataFrame:
    index = frame.index
    if not isinstance(index, pd.DatetimeIndex) or index.tz is None:
        return frame
    return frame.set_axis(index.tz_convert("Asia/Kolkata").tz_localize(None).normalize())


def market_data_from_panel(
    panel: Mapping[str, pd.DataFrame],
    *,
    source: str,
    synthetic: bool,
    adjusted: bool,
    exchange: str = "NSE",
    members: pd.DataFrame | None = None,
    delistings: pd.DataFrame | None = None,
    point_in_time_universe: bool = False,
    calendar: Iterable[date] | None = None,
    suspended: frozenset[str] = frozenset(),
    real_moves: frozenset[tuple[str, date]] = frozenset(),
) -> MarketData:
    """``panel`` holds one frame per field, with sessions down and symbols across.

    A stock that did not trade on a session has NaN in all five frames. Anything else that is
    missing is an error, because dropping it quietly would change the test results.

    Without ``members`` every stock counts as a member while it has prices. Set
    ``point_in_time_universe`` only when ``members`` includes the stocks that later left.
    A model trained without it is never approved. Real data also needs ``calendar``, for
    example ``harness.calendar.SessionCalendar().sessions(start, end)``.
    """
    if not adjusted:
        raise DataQualityError("prices must be adjusted for splits and bonuses before training")
    if point_in_time_universe and members is None:
        raise ValueError("a point-in-time universe needs a members table")
    wide = {name: _indian_dates(panel[name]) for name in FIELDS}
    close = wide["close"]
    if any(
        not (f.index.equals(close.index) and f.columns.equals(close.columns)) for f in wide.values()
    ):
        raise DataQualityError("the five frames must have the same sessions and symbols, in order")
    present = np.stack([frame.notna().to_numpy() for frame in wide.values()]).sum(axis=0)
    partial = int(((present > 0) & (present < len(FIELDS))).sum())
    if partial:
        raise DataQualityError(f"{partial} bars have some values missing")
    empty_sessions = close.index[(present == 0).all(axis=1)]
    empty_symbols = close.columns[(present == 0).all(axis=0) & (members is None)]
    if len(close) and (len(empty_sessions) or len(empty_symbols)):
        examples = [str(x) for x in [*empty_sessions[:3], *empty_symbols[:3]]]
        raise DataQualityError(f"sessions or symbols with no prices at all, for example {examples}")
    long = pd.concat({name: frame.stack() for name, frame in wide.items()}, axis=1).dropna()
    long.index.names = ["session", "symbol"]
    bars = long.reset_index()
    bars["instrument_id"] = f"{exchange}:" + bars.pop("symbol").astype(str)
    if members is None:
        first = bars.groupby("instrument_id")["session"].min()
        table = pd.DataFrame({"instrument_id": first.index, "start": first.to_numpy()})
        table["end"] = pd.NaT
    else:
        table = members
    return MarketData(
        bars=bars,
        members=table,
        delistings=pd.DataFrame(columns=list(DELISTING_COLUMNS))
        if delistings is None
        else delistings,
        kind=DataKind.SAMPLE if synthetic else DataKind.REAL,
        source=source,
        point_in_time_universe=point_in_time_universe,
        suspended=suspended,
        real_moves=real_moves,
        calendar=None if calendar is None else pd.DatetimeIndex(pd.to_datetime(list(calendar))),
    )
