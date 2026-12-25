"""The stocks a model may look at, chosen on each date from what was known then.

There is no licensed history of who was in which index. So the universe is the most traded stocks:
chosen again at the start of each calendar quarter, from the turnover of the sessions before it.
Stocks that later left the exchange's files stay in, or every test would look better than it was.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date

import numpy as np
import pandas as pd

from .adapters import market_data_from_panel
from .data import MAX_TRAILING_GAP, MIN_YEARLY_LEAVERS, MarketData, NotEnoughHistory

WINDOW = 60
"""Sessions of turnover behind each choice."""


def most_traded(
    panel: Mapping[str, pd.DataFrame],
    most: int,
    *,
    source: str,
    synthetic: bool,
    adjusted: bool,
    calendar: Iterable[date] | None = None,
    real_moves: frozenset[tuple[str, date]] = frozenset(),
) -> MarketData:
    """``panel`` must hold every stock the source ever had, also those that are gone.

    A stock whose bars end early counts as gone, for a price nobody recorded: the labels then
    assume a heavy loss. A changed symbol looks the same, which makes the tests harder, not easier.
    """
    close, volume = panel["close"], panel["volume"]
    traded = close.where(volume > 0).notna()
    seen = traded.any(axis=0)
    close, traded = close.loc[:, seen], traded.loc[:, seen]
    turnover = (close * volume.loc[:, seen]).where(traded)
    sessions = pd.DatetimeIndex(close.index)
    if len(sessions) <= WINDOW:
        raise NotEnoughHistory(f"not enough history: need more than {WINDOW} sessions of prices")

    members, first = [], [WINDOW, *_quarter_starts(sessions)]
    for start, following in zip(first, [*first[1:], None], strict=True):
        before = turnover.iloc[start - WINDOW : start]
        # A stock that hardly trades has no usual turnover.
        usual = before.median()[before.notna().sum() >= WINDOW // 2]
        end = pd.NaT if following is None else sessions[following - 1]
        # Equal turnover is settled by name, so that a repeat chooses the same.
        for symbol in usual.sort_index().sort_values(ascending=False, kind="stable").index[:most]:
            members.append((f"NSE:{symbol}", sessions[start], end))
    if not members:
        raise NotEnoughHistory("no stock traded on enough sessions")

    # The newest session on which each stock traded.
    last = pd.Series(sessions[::-1][traded.to_numpy()[::-1].argmax(axis=0)], index=close.columns)
    gone = last[(last < sessions[max(0, len(sessions) - 1 - MAX_TRAILING_GAP)]).to_numpy()]
    chosen = sorted({name.removeprefix("NSE:") for name, _, _ in members})
    left = gone[gone.index.isin(chosen)]
    return market_data_from_panel(
        {name: panel[name].loc[:, chosen].where(traded[chosen]) for name in panel},
        source=source,
        synthetic=synthetic,
        adjusted=adjusted,
        members=pd.DataFrame(members, columns=["instrument_id", "start", "end"]),
        delistings=pd.DataFrame(
            {
                "instrument_id": [f"NSE:{symbol}" for symbol in left.index],
                "last_session": left.to_numpy(),
                "terminal_price": np.nan,
            }
        ),
        point_in_time_universe=_has_leavers(len(close.columns), len(gone), len(sessions)),
        calendar=calendar,
        real_moves=real_moves,
    )


def _quarter_starts(sessions: pd.DatetimeIndex) -> list[int]:
    """The place of each quarter's first session, after the first ``WINDOW``."""
    quarter = sessions.year * 4 + sessions.quarter
    changed = np.flatnonzero(np.diff(quarter)) + 1
    return [int(at) for at in changed if at > WINDOW]


def _has_leavers(names: int, gone: int, sessions: int) -> bool:
    """Whether the source really kept the stocks that left.

    ``MarketData`` can't tell here: a stock that only trades less also leaves the universe. So look
    at who left the source. With too little data to say, the answer is no.
    """
    years = sessions / 250
    return years >= 2 and names >= 50 and gone >= MIN_YEARLY_LEAVERS * names * years


__all__ = ["WINDOW", "most_traded"]
