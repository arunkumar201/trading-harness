"""Input types this package reads. Other packages convert their own types into these.

``Quote`` and ``MarketEvent`` are the only way market data gets in, so nothing here depends on a
data vendor or on another package in the repo.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol

MAX_ONE_DAY_GAP = Decimal("0.20")
"""NSE's widest daily price band. A bigger jump is often a split or a bonus, not a real move."""


@dataclass(frozen=True, slots=True)
class Quote:
    """One price update. ``instrument_id`` looks like ``NSE:RELIANCE``."""

    instrument_id: str
    price: Decimal
    exchange_ts: datetime
    """When the exchange says the trade happened. Timezone-aware."""
    received_ts: datetime
    """When our feed handler got it. Timezone-aware."""
    source: str
    day_volume: int | None = None
    """Shares traded so far today, as the feed reports it."""
    prev_close: Decimal | None = None
    """Previous close, adjusted by the exchange for corporate actions."""
    is_sample: bool = False
    """True for made-up or replayed data. Anything produced from it carries the same label."""


@dataclass(frozen=True, slots=True)
class MarketEvent:
    """News, a corporate action or a macro event. The text is untrusted outside content."""

    event_id: str
    kind: str
    """For example ``news``, ``corporate_action``, ``macro``."""
    headline: str
    source: str
    occurred_at: datetime
    received_at: datetime
    instruments: tuple[str, ...] = ()
    tags: frozenset[str] = field(default_factory=frozenset)
    severity: float = 0.0
    """0 (minor) to 1 (major)."""
    impact: float | None = None
    """Expected effect on the listed instruments: -1 (bad) to 1 (good). None when unknown."""
    verified: bool = False
    """True once a second source or an official filing confirms it."""
    retracts: tuple[str, ...] = ()
    """Ids of earlier events or evidence that this one withdraws."""
    reasons: Mapping[str, str] = field(default_factory=dict)
    """Why it bears on an instrument, for those where that is known."""
    day_only: bool = False
    """The source gives the day and no time, as NSE's announcements do. ``occurred_at`` is then
    the end of that day, or when it was received if that was earlier."""
    is_sample: bool = False


@dataclass(frozen=True, slots=True)
class AccountDay:
    """The account's result in one session, for the daily loss rule."""

    session: date
    """The trading day that ``loss`` belongs to."""
    loss: Decimal
    """Equity at the start of the session less equity now. Negative on a day in profit."""
    max_daily_loss: Decimal
    """The risk limit that stops trading."""
    as_of: datetime
    """When these figures were true. Timezone-aware."""
    is_sample: bool = False


@dataclass(frozen=True, slots=True)
class ForecastUpdate:
    """A new forecast of one stock and horizon, beside the one before it."""

    instrument_id: str
    session: date
    """The last trading day whose prices the new forecast used."""
    horizon_sessions: int
    probability: float
    """The chance of a gain, from 0 to 1."""
    previous: float
    rises: bool
    """The direction: whether the model expects the price to rise rather than fall."""
    previous_rises: bool
    model_version: str
    previous_model_version: str
    made_at: datetime
    """When the new forecast was saved. Timezone-aware."""
    is_sample: bool = False


@dataclass(frozen=True, slots=True)
class DailyBar:
    """One finished daily bar. Every bar in one reply must use the same adjustment basis."""

    day: date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


@dataclass(frozen=True, slots=True)
class DailyHistory:
    bars: tuple[DailyBar, ...]
    source: str
    adjusted: bool
    """True when splits, bonuses and dividends are already in the prices."""
    is_sample: bool = False


class PriceHistory(Protocol):
    def daily(self, instrument_id: str, start: date, end: date) -> DailyHistory:
        """Finished daily bars from ``start`` to ``end``, both included. Missing days are absent."""
        ...

    def share_ratio(self, instrument_id: str, after: date, through: date) -> Decimal | None:
        """Shares held on ``through`` for each one held on ``after``, from splits and bonuses with
        an ex-date later than ``after``. None when the source has no record of them."""
        ...
