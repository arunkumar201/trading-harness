"""Is the market rising, falling, going nowhere or unusually restless?

Fixed rules on the closes of an equal-weight index of every stock the provider lists, the same
index as in the market overview. Nothing is learned from the data and nothing is forecast: it
describes the sessions up to one day.

- trend: the index against its average of the last ``TREND_SESSIONS`` sessions.
- volatility: the standard deviation of its last ``VOLATILITY_SESSIONS`` daily moves, against the
  median of that same figure over the last ``USUAL_SESSIONS`` sessions.

``volatile`` is checked first, so it wins when the index is trending as well: a trend is least
reliable then. ``trend_pct`` still says which way the index leans.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Literal, cast

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from harness.domain import DataMeta
from harness.market import MarketDataProvider, daily_moves, index_level

TREND_SESSIONS = 100
TREND_BAND = 0.02
"""Within 2% of the average is sideways."""
VOLATILITY_SESSIONS = 20
USUAL_SESSIONS = 252
VOLATILE_RATIO = 1.5
MIN_SESSIONS = TREND_SESSIONS
FIRST_DAY = date(1990, 1, 1)
"""The earliest day that can be asked for."""

_NEEDED = USUAL_SESSIONS + VOLATILITY_SESSIONS
Regime = Literal["bullish", "bearish", "sideways", "volatile", "unknown"]


class MarketRegime(BaseModel):
    """The state of the market after ``meta.as_of``, and the figures that decided it.

    The figures are null when the state is ``unknown``.
    """

    state: Regime
    index: str = "Equal-weight universe"
    trend_pct: float | None = Field(
        default=None, description="Index above (+) or below (-) its 100-session average, percent."
    )
    volatility_pct: float | None = Field(
        default=None, description="Standard deviation of the last 20 daily moves, percent."
    )
    usual_volatility_pct: float | None = Field(
        default=None, description="Median of volatility_pct over the last year."
    )
    volatility_ratio: float | None = Field(
        default=None, description="Volatility over its median. Null if the median is zero."
    )
    sessions: int = Field(description="Sessions of history used, at most 272.")
    members: int = Field(description="Stocks with a price in the newest session used.")
    meta: DataMeta


def market_regime(provider: MarketDataProvider, as_of: date | None = None) -> MarketRegime:
    """The regime after the last session up to ``as_of``, from no later price."""
    meta = provider.meta()
    newest = provider.last_session()
    day = min(as_of or newest, newest)
    symbols = [i.symbol for i in provider.instruments()]
    since = day - timedelta(days=round(_NEEDED * 1.6))
    frame = provider.panel(symbols, start=since, end=day)["close"]
    close = frame.to_numpy(dtype=float)
    priced = np.isfinite(close).sum(axis=1)
    # A session without any price is missing, not calm.
    close, days = close[priced > 0][-_NEEDED:], frame.index[priced > 0]

    meta.as_of = cast("pd.Timestamp", days[-1]).date() if len(days) else None
    if day < newest and not meta.synthetic:
        meta.issues.append(
            "The index holds the stocks that trade in the newest session, so companies that left "
            "the market since this day are missing."
        )
    sessions, members = len(close), int(priced[priced > 0][-1]) if len(days) else 0
    if sessions < MIN_SESSIONS:
        return MarketRegime(state="unknown", sessions=sessions, members=members, meta=meta)

    level = pd.Series(index_level(daily_moves(close)))
    trend = float(level.iloc[-1] / level.iloc[-TREND_SESSIONS:].mean() - 1.0)
    spreads = level.pct_change().rolling(VOLATILITY_SESSIONS).std().dropna()
    volatility, usual = float(spreads.iloc[-1]), float(spreads.median())
    return MarketRegime(
        state=_state(trend, volatility, usual),
        trend_pct=round(trend * 100, 2),
        volatility_pct=round(volatility * 100, 3),
        usual_volatility_pct=round(usual * 100, 3),
        volatility_ratio=round(volatility / usual, 2) if usual > 0 else None,
        sessions=sessions,
        members=members,
        meta=meta,
    )


def _state(trend: float, volatility: float, usual: float) -> Regime:
    if volatility > 0 and volatility >= VOLATILE_RATIO * usual:
        return "volatile"
    if trend > TREND_BAND:
        return "bullish"
    if trend < -TREND_BAND:
        return "bearish"
    return "sideways"
