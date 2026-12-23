"""Training rows: the features of one day, what happened after it, and when each was known."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pandas as pd

from .costs import CostSettings, round_trip_cost
from .data import MarketData
from .features import FEATURES, FeatureSpec, build_features, feature_set_version
from .labels import build_labels
from .types import ForecastSpec

LABEL_HORIZONS = (1, 5, 20)
IST = ZoneInfo("Asia/Kolkata")
# The closing auction ends then, since August 2026. Before that the market shut at 15:30.
LAST_PRICE = time(15, 35)


def after_close(day: date) -> datetime:
    """When the bar of a normal session is final. An evening session closes later."""
    return datetime.combine(day, LAST_PRICE, IST)


def build_dataset(
    data: MarketData,
    *,
    horizons: Iterable[int] = LABEL_HORIZONS,
    specs: Iterable[FeatureSpec] | None = None,
    costs: CostSettings | None = None,
    closed_at: Callable[[date], datetime] = after_close,
) -> pd.DataFrame:
    """The rows of ``build_features`` with their labels and their origin.

    ``net_return_5`` is the return from the next session's open to the close of the 5th session,
    after charges and slippage. It is NaN when the result is not known yet or the order could not
    be filled. ``net_return_1`` buys and sells on one day, and still pays delivery charges.

    ``available_at`` is when the features could first be known and ``label_available_at_5`` when
    the label could. Pass ``as_of.closing_times(calendar)`` as ``closed_at`` for real data: a
    muhurat session closes in the evening.
    """
    chosen = tuple(FEATURES.values() if specs is None else specs)
    frame = build_features(data, chosen)
    keys = frame[["instrument_id", "session"]]
    cost = round_trip_cost(
        frame["instrument_id"],
        frame["session"],
        frame["median_turnover"],
        frame["daily_volatility"],
        costs or CostSettings(),
    )
    known = {pd.Timestamp(day): closed_at(day.date()) for day in data.sessions}
    known = {day: pd.Timestamp(at).tz_convert("UTC") for day, at in known.items()}
    frame["available_at"] = keys["session"].map(known)
    for horizon in horizons:
        # The target and loss levels don't touch the return.
        labels = build_labels(data, keys, ForecastSpec(horizon=horizon, target=0.05, loss=0.05))
        done = labels["ret"].notna()
        frame[f"net_return_{horizon}"] = labels["ret"] - cost
        frame[f"label_available_at_{horizon}"] = labels["label_end"].where(done).map(known)
    frame["feature_version"] = feature_set_version(chosen)
    frame["dataset_version"] = data.fingerprint()
    return frame


__all__ = ["LABEL_HORIZONS", "after_close", "build_dataset"]
