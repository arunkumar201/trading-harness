"""Made-up market data for tests and demos. It is always marked SAMPLE.

It contains delistings, suspensions, late listings and circuit locks, because real data has them.
``signal`` plants a pattern that a model can find. ``signal=0`` has none, so a good test
must report that the model found nothing.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from .data import MarketData
from .types import DataKind

SOURCE = "generated sample data, not market prices"


def sample_market(
    *,
    stocks: int = 40,
    sessions: int = 500,
    signal: float = 0.0,
    seed: int = 1,
    start: date = date(2021, 1, 4),
) -> MarketData:
    rng = np.random.default_rng(seed)
    calendar = pd.bdate_range(start, periods=sessions)
    names = [f"{'NSE' if i % 4 else 'BSE'}:SAMPLE{i:03d}" for i in range(stocks)]
    log_vol = np.zeros(sessions)
    for t in range(1, sessions):
        log_vol[t] = 0.97 * log_vol[t - 1] + rng.normal(0, 0.08)
    market = rng.normal(0, 0.008, sessions) * np.exp(log_vol)
    size = rng.uniform(0.012, 0.028, stocks)
    shocks = rng.standard_t(6, (sessions, stocks)) * size / np.sqrt(1.5)
    drift = np.zeros((sessions, stocks))
    for t in range(1, sessions):
        # A slow hidden drift per stock: past winners keep winning when signal > 0.
        drift[t] = 0.98 * drift[t - 1] + rng.normal(0, 0.2, stocks)
    returns = market[:, None] + shocks * np.exp(log_vol)[:, None] + signal * size * drift
    returns = np.clip(returns, -0.2, 0.2)
    close = rng.uniform(80, 2500, stocks) * np.cumprod(1 + returns, axis=0)
    before = np.vstack([close[:1], close[:-1]])
    opened = before * (1 + returns * rng.uniform(0, 0.6, returns.shape))
    wiggle = size * 0.5
    high = np.maximum(opened, close) * (1 + rng.exponential(wiggle, returns.shape))
    low = np.minimum(opened, close) * (1 - np.minimum(rng.exponential(wiggle, returns.shape), 0.15))
    volume = np.round(rng.lognormal(13, 0.4, returns.shape))

    present = np.ones((sessions, stocks), dtype=bool)
    members, gone = [], []
    for j, name in enumerate(names):
        first, last = 0, None
        if j % 10 == 3:
            first = int(rng.integers(sessions // 10, sessions // 3))
            present[:first, j] = False
        if j % 10 == 7:
            last = int(rng.integers(sessions // 2, sessions - 20))
            present[last + 1 :, j] = False
            terminal = np.nan if j % 20 == 7 else float(close[last, j] * 0.6)
            gone.append((name, calendar[last], terminal))
        if j % 10 == 5:
            pause = int(rng.integers(sessions // 3, sessions // 2))
            present[pause : pause + int(rng.integers(3, 25)), j] = False
        if j % 10 == 9:
            lock = int(rng.integers(sessions // 3, sessions - 5))
            for prices in (opened, high, low):
                prices[lock, j] = close[lock, j]
        members.append((name, calendar[first], calendar[last] if last is not None else pd.NaT))
    rows, columns = np.nonzero(present)
    bars = pd.DataFrame(
        {
            "instrument_id": np.array(names, dtype=object)[columns],
            "session": calendar[rows],
            "open": opened[rows, columns],
            "high": high[rows, columns],
            "low": low[rows, columns],
            "close": close[rows, columns],
            "volume": volume[rows, columns],
        }
    )
    return MarketData(
        bars=bars,
        members=pd.DataFrame(members, columns=["instrument_id", "start", "end"]),
        delistings=pd.DataFrame(gone, columns=["instrument_id", "last_session", "terminal_price"]),
        kind=DataKind.SAMPLE,
        source=SOURCE,
        point_in_time_universe=True,
    )
