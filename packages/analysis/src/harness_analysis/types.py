"""What goes into the engine and what comes out."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from functools import cached_property
from typing import Literal

from pydantic import BaseModel, ConfigDict

from harness_analysis.score import MacdState, RsiState, Signal, Trend, VolumeState


class Quality(StrEnum):
    OK = "ok"
    STALE = "stale"
    SUSPECT = "suspect"
    SIMULATED = "simulated"


@dataclass(frozen=True, slots=True)
class LiveQuote:
    """One price update. ``instrument`` is ``NSE:SYMBOL`` or ``BSE:SYMBOL``.

    ``ts`` is the exchange's time and must carry a time zone. ``day_volume`` is the number of
    shares traded so far today. The day's open, high and low are used when the feed sends them,
    which matters if the service starts after 09:15.
    """

    instrument: str
    last: float
    ts: datetime
    sequence: int
    day_volume: int
    quality: Quality = Quality.OK
    day_open: float | None = None
    day_high: float | None = None
    day_low: float | None = None
    price_jump: bool = False  # the feed found it far from the last close


# "live": updating. "stale": the market is open but no price has come for a while.
# "closed": the figures are for a finished session.
Status = Literal["live", "stale", "closed"]
Basis = Literal["same_time_of_day", "full_day", "unavailable"]
EventKind = Literal["signal_changed", "breakout", "lost_ma20", "regained_ma20", "volume_surge"]


class Volume(BaseModel):
    """``ratio`` compares today with usual: at the same time of day, or with whole past days."""

    ratio: float | None
    basis: Basis
    state: VolumeState | None


class Macd(BaseModel):
    dif: float
    dea: float
    bar: float
    state: MacdState


class Rsi(BaseModel):
    rsi6: float
    rsi12: float
    rsi24: float
    state: RsiState


class Intraday(BaseModel):
    """Today only. Each is null until there is enough of today to work it out."""

    vwap: float | None = None
    opening_high: float | None = None
    opening_low: float | None = None
    ema9_5m: float | None = None
    ema21_5m: float | None = None


class Pattern(BaseModel):
    name: str
    direction: str
    strength: str
    date: str


class Check(BaseModel):
    """``passed`` is null when it can't be judged."""

    check: str
    passed: bool | None


class Technicals(BaseModel):
    score: int
    signal: Signal
    trend: Trend
    ma5: float
    ma10: float
    ma20: float
    ma60: float
    bias_ma5_pct: float
    macd: Macd
    rsi: Rsi
    support: list[float]
    resistance: list[float]
    checklist: list[Check]
    reasons: list[str]
    risks: list[str]


class Analysis(BaseModel):
    """Shared by everyone who asks while nothing changes, so it can't be changed."""

    model_config = ConfigDict(frozen=True)

    instrument: str
    status: Status
    session: date
    price_time: datetime | None
    price: float
    change_pct: float | None
    open: float
    high: float
    low: float
    volume_traded: int
    volume: Volume
    intraday: Intraday
    technicals: Technicals | None
    patterns: list[Pattern]
    synthetic: bool
    notes: list[str]

    @cached_property
    def json_text(self) -> str:
        """The same as ``model_dump_json``, worked out once for every listener."""
        return self.model_dump_json()


class Event(BaseModel):
    """A change worth noticing. It is raised when a one-minute slot ends."""

    seq: int
    instrument: str
    time: datetime
    kind: EventKind
    message: str
