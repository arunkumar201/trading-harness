"""One row of figures for every stock, to filter and sort by.

Everything comes from daily bars up to the newest finished session, and from no later price. A stock
without a price in that session has no row: its old price would pass for today's.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from harness.domain import DataMeta, Instrument
from harness.market import MarketDataProvider, Panel

HISTORY_DAYS = 400
YEAR_DAYS = 365
RSI_PERIOD = 14
SMA_PERIOD = 50
NAMES_SHOWN = 5


class ScreenerRow(BaseModel):
    symbol: str
    name: str
    sector: str
    last: float = Field(description="Close of the newest session.")
    change_pct: float = Field(description="From the stock's previous close, percent.")
    volume: int
    rsi_14: float | None = Field(description="Wilder's RSI. Null under 15 sessions.")
    sma_50: float | None = Field(description="Mean of the last 50 closes. Null under 50 sessions.")
    high_52w: float = Field(description="Highest price of the last 365 days, or since listing.")
    low_52w: float = Field(description="Lowest price of the last 365 days, or since listing.")


class ScreenerData(BaseModel):
    """One page of the stocks, in the order of the instrument list. ``total`` counts every page."""

    rows: list[ScreenerRow]
    total: int
    meta: DataMeta


def screener(provider: MarketDataProvider, *, limit: int, offset: int = 0) -> ScreenerData:
    instruments = provider.instruments()
    meta = provider.meta()
    newest = provider.last_session()
    symbols = [i.symbol for i in instruments]
    panel = provider.panel(symbols, start=newest - timedelta(days=HISTORY_DAYS), end=newest)
    a_year_ago = pd.Timestamp(newest - timedelta(days=YEAR_DAYS))
    year = panel["close"].index > a_year_ago
    rows, left = [], []
    for column, instrument in enumerate(instruments):
        row = _row(instrument, panel, column, year)
        if row is None:
            left.append(instrument.symbol)
        else:
            rows.append(row)
    if left:
        more = f" and {len(left) - NAMES_SHOWN} more" if len(left) > NAMES_SHOWN else ""
        meta.issues.append(f"No usable price history for {', '.join(left[:NAMES_SHOWN])}{more}.")
    return ScreenerData(rows=rows[offset : offset + limit], total=len(rows), meta=meta)


def _row(instrument: Instrument, panel: Panel, column: int, year: np.ndarray) -> ScreenerRow | None:
    """None without a price in the newest session and an earlier one to compare it with."""
    prices = panel["close"].to_numpy()[:, column]
    traded = np.isfinite(prices)
    closes = prices[traded].tolist()
    if len(closes) < 2 or not traded[-1] or closes[-2] <= 0:
        return None
    recent = traded & year
    return ScreenerRow(
        symbol=instrument.symbol,
        name=instrument.name,
        sector=instrument.sector,
        last=round(closes[-1], 4),
        change_pct=round((closes[-1] / closes[-2] - 1) * 100, 4),
        volume=int(panel["volume"].to_numpy()[-1, column]),
        rsi_14=_rsi(closes),
        sma_50=round(sum(closes[-SMA_PERIOD:]) / SMA_PERIOD, 4)
        if len(closes) >= SMA_PERIOD
        else None,
        high_52w=round(float(panel["high"].to_numpy()[recent, column].max()), 4),
        low_52w=round(float(panel["low"].to_numpy()[recent, column].min()), 4),
    )


def _rsi(closes: Sequence[float]) -> float | None:
    """The chart's RSI: a plain mean of the first 14 changes, then Wilder's smoothing."""
    if len(closes) <= RSI_PERIOD:
        return None
    gain = loss = 0.0
    for i in range(1, len(closes)):
        change = closes[i] - closes[i - 1]
        weight = min(i, RSI_PERIOD)
        gain += (max(change, 0.0) - gain) / weight
        loss += (max(-change, 0.0) - loss) / weight
    return round(100 * gain / (gain + loss), 4) if gain + loss else 50.0
