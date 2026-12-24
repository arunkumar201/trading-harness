"""Prices in the shape the formulas read: bars down, stocks across, with a stock's gaps moved up.

A stock that did not trade on a day has no bar for it, as on a chart. So its earlier bars slide down
over the hole, and the last row is the newest bar of every stock.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal, cast

import numpy as np
import pandas as pd

from harness.market import FIELDS, MarketDataProvider, Panel

Array = np.ndarray[Any, np.dtype[Any]]
DailyInterval = Literal["1d", "1w", "1mo"]
Interval = Literal["1m", "5m", "15m", "1h", "1d", "1w", "1mo"]
Period = Literal["day", "week", "month", "quarter", "year"]


@dataclass(frozen=True, eq=False)
class Bars:
    """Every array is bars x stocks. A row above a stock's first bar is NaN."""

    open: Array
    high: Array
    low: Array
    close: Array
    volume: Array
    days: Array
    """The day in India on which each bar starts, ``datetime64[D]``."""
    interval: Interval
    daily: Panel
    """The daily prices of the same stocks, which pivots are made from."""


def period_of(days: Array, period: Period) -> Array:
    """A whole number for each day that is the same all through a period, and grows."""
    number = days.astype("datetime64[D]").astype(np.int64)
    if period == "day":
        return number
    if period == "week":
        return cast("Array", (number + 3) // 7)  # 1970-01-01 was a Thursday
    months = days.astype("datetime64[M]").astype(np.int64)
    return cast("Array", months // {"month": 1, "quarter": 3, "year": 12}[period])


def days_of(index: pd.Index[Any]) -> Array:
    return index.to_numpy().astype("datetime64[D]")


def read_bars(provider: MarketDataProvider, symbols: list[str], interval: DailyInterval) -> Bars:
    """Every finished session that the provider has, so that a value never depends on the range."""
    daily = provider.panel(symbols, end=provider.last_session())
    panel = daily
    if interval != "1d":
        panel = grouped(daily, "week" if interval == "1w" else "month")
    traded = np.isfinite(panel["close"].to_numpy())
    # False sorts before True, and a stable sort keeps the days in order.
    order = np.argsort(traded, axis=0, kind="stable")
    there = np.take_along_axis(traded, order, axis=0)
    fields = {
        name: np.where(there, np.take_along_axis(panel[name].to_numpy(), order, axis=0), np.nan)
        for name in FIELDS
    }
    days = days_of(panel["close"].index)[order]
    return Bars(**fields, days=days, interval=interval, daily=daily)


def grouped(daily: Panel, period: Period) -> Panel:
    """Weekly or longer bars, each named by its first session. The last one can still be open."""
    index = daily["close"].index
    keys = period_of(days_of(index), period)
    first = np.flatnonzero(np.r_[True, keys[1:] != keys[:-1]])

    def by(name: str) -> Any:
        return daily[name].groupby(keys)

    out = {
        "open": by("open").first(),
        "high": by("high").max(),
        "low": by("low").min(),
        "close": by("close").last(),
        "volume": by("volume").sum(),
    }
    return {name: values.set_axis(index[first], axis=0) for name, values in out.items()}


def intraday_bars(
    rows: Sequence[Mapping[str, Any]], days: Sequence[date], interval: Interval, daily: Panel
) -> Bars:
    """One stock's bars from the live feed."""
    fields = {
        name: np.array([row[name] for row in rows], dtype=float).reshape(-1, 1) for name in FIELDS
    }
    return Bars(
        **fields,
        days=np.array(days, dtype="datetime64[D]").reshape(-1, 1),
        interval=interval,
        daily=daily,
    )
