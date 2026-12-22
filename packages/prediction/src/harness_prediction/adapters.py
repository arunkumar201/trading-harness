"""Turn the wide price panel used by ``packages/harness`` into this package's ``MarketData``."""

from __future__ import annotations

from collections.abc import Mapping

import pandas as pd

from .data import DELISTING_COLUMNS, MarketData
from .types import DataKind

FIELDS = ("open", "high", "low", "close", "volume")


def market_data_from_panel(
    panel: Mapping[str, pd.DataFrame],
    *,
    source: str,
    synthetic: bool,
    adjusted: bool,
    exchange: str = "NSE",
    members: pd.DataFrame | None = None,
    delistings: pd.DataFrame | None = None,
) -> MarketData:
    """``panel`` holds one frame per field, with sessions down and symbols across.

    Without ``members`` every stock counts as a member while it has prices. That is a biased
    universe unless the source also keeps stocks that left, so such a model is never approved.
    """
    if not adjusted:
        raise ValueError("prices must be adjusted for splits and bonuses before training")
    wide = {name: panel[name] for name in FIELDS}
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
        point_in_time_universe=members is not None,
    )
