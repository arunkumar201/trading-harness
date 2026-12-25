"""Alert rules: what a person can ask to be told about."""

from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from ..clock import IST
from ..notify.base import Severity
from ..notify.inapp import IN_APP
from .message import check_message

InstrumentId = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2,10}:[A-Z0-9&_.\-]{1,40}$")]
Word = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Percent = Annotated[Decimal, Field(gt=0, le=100, max_digits=8)]


Side = Literal["above", "below", "crossing", "crossing_up", "crossing_down"]
"""``above`` and ``below`` can be true from the start. The others wait for a change: a value that is
already past the level fires nothing. ``crossing`` is either way."""


class Interval(StrEnum):
    M1 = "1m"
    M5 = "5m"
    M15 = "15m"
    H1 = "1h"
    D1 = "1d"

    @property
    def seconds(self) -> int | None:
        """None for a daily bar, which is as long as its session."""
        return {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "1d": None}[self.value]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class PriceLevel(_Model):
    """The price is at or beyond a level, or gets there from the other side."""

    kind: Literal["price_level"] = "price_level"
    side: Side
    level: Decimal = Field(gt=0, max_digits=18)
    rearm_pct: Annotated[Decimal, Field(ge=0, le=20)] = Decimal("0.1")
    """For a repeating alert: how far back past the level, in percent, before it can fire again.
    Not used by ``crossing``, where the way back is an occurrence too: set a cooldown instead."""


class PercentMove(_Model):
    """The price moved by a percentage, from the previous close or inside a short window."""

    kind: Literal["percent_move"] = "percent_move"
    direction: Literal["up", "down", "either"] = "either"
    pct: Percent
    window_seconds: int | None = Field(default=None, ge=10, le=3600)
    """None compares with the previous close."""


class VolumeJump(_Model):
    """The current bar's volume is a multiple of this session's recent average.

    With ``1d`` it is the whole day's volume beside the average of the sessions before it, which
    only an app that checks each day's close can tell.
    """

    kind: Literal["volume_jump"] = "volume_jump"
    multiple: float = Field(gt=1, le=1000)
    interval: Literal[Interval.M1, Interval.M5, Interval.M15, Interval.D1] = Interval.M5
    lookback_bars: int = Field(default=20, ge=2, le=200)
    min_bars: int = Field(default=5, ge=2, le=200)
    """Stay quiet until this many finished bars, of the session or of a day each, are known."""

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.min_bars > self.lookback_bars:
            raise ValueError("min_bars can't be more than lookback_bars")
        return self


class IndicatorCondition(_Model):
    """A technical indicator, judged only when a bar closes, so that it never repaints.

    ``rsi`` and ``macd_histogram`` are compared with ``level``. For ``sma`` and ``ema`` the bar's
    close is compared with the average itself, or with ``slow_period`` the average is compared with
    a slower one of the same kind. The Bollinger bands, two standard deviations from the average of
    ``period`` closes, are compared with the close too.
    """

    kind: Literal["indicator"] = "indicator"
    indicator: Literal["rsi", "sma", "ema", "macd_histogram", "bollinger_upper", "bollinger_lower"]
    side: Side
    period: int = Field(default=14, ge=2, le=400)
    """Not used by ``macd_histogram``, which is always 12, 26, 9."""
    slow_period: int | None = Field(default=None, ge=3, le=400)
    level: float | None = None
    interval: Interval = Interval.M5

    @model_validator(mode="after")
    def _level_fits(self) -> Self:
        needs_level = self.indicator in ("rsi", "macd_histogram")
        if needs_level and self.level is None:
            raise ValueError(f"{self.indicator} needs a level")
        if not needs_level and self.level is not None:
            raise ValueError(f"{self.indicator} compares the price with a line, not a level")
        if self.indicator == "rsi" and self.level is not None and not 0 < self.level < 100:
            raise ValueError("an rsi level is between 0 and 100")
        if self.slow_period is not None:
            if self.indicator not in ("sma", "ema"):
                raise ValueError("only sma and ema can be compared with a slower average")
            if self.slow_period <= self.period:
                raise ValueError("slow_period must be more than period")
        return self


class EventMatch(_Model):
    """News, a filing or a macro event. Every filter that is set must match."""

    kind: Literal["event"] = "event"
    kinds: tuple[Word, ...] = Field(default=(), max_length=20)
    tags: tuple[Word, ...] = Field(default=(), max_length=20)
    """Any one of these tags."""
    keywords: tuple[Word, ...] = Field(default=(), max_length=20)
    """Any one of these whole words or phrases in the headline."""
    min_severity: float = Field(default=0, ge=0, le=1)
    verified_only: bool = False


class StaleFeed(_Model):
    """No price for this long while the market is open."""

    kind: Literal["stale_feed"] = "stale_feed"
    seconds: int = Field(default=60, ge=30, le=3600)


class DailyLoss(_Model):
    """The account's loss today has reached this share of the daily loss limit."""

    kind: Literal["daily_loss"] = "daily_loss"
    pct_of_limit: Percent = Decimal(80)


class ForecastChange(_Model):
    """A new forecast turns the direction, or moves the chance of a gain this far from the one
    before it by the same model."""

    kind: Literal["forecast_change"] = "forecast_change"
    points: Percent = Decimal(10)
    """In percentage points: from 50% to 60% is 10."""


class QuietHours(_Model):
    """A daily window in IST. It may run over midnight."""

    start: time
    end: time

    @model_validator(mode="after")
    def _clear(self) -> Self:
        if self.start.tzinfo or self.end.tzinfo:
            raise ValueError("quiet times are in IST, so give them without a zone")
        if self.start == self.end:
            raise ValueError("start and end of the quiet time must differ")
        return self

    def covers(self, at: datetime) -> bool:
        now = at.astimezone(IST).time()
        if self.start < self.end:
            return self.start <= now < self.end
        return now >= self.start or now < self.end


Trigger = Annotated[
    PriceLevel
    | PercentMove
    | VolumeJump
    | IndicatorCondition
    | EventMatch
    | StaleFeed
    | DailyLoss
    | ForecastChange,
    Field(discriminator="kind"),
]


def works_on_closes(trigger: Trigger) -> bool:
    """Whether a day's closing price and volume are enough to judge it."""
    match trigger:
        case PriceLevel():
            return True
        case PercentMove():
            return trigger.window_seconds is None
        case VolumeJump():
            return trigger.interval is Interval.D1
        case _:
            return False


class AlertSpec(_Model):
    name: Word
    instrument_id: InstrumentId | None = None
    """None for a daily loss rule. An event rule may leave it out, which means any instrument."""
    trigger: Trigger
    severity: Severity = "info"
    channels: tuple[Word, ...] = Field(default=(IN_APP,), min_length=1, max_length=8)
    repeat: Literal["once", "every"] = "once"
    """``once`` ends the rule after it fires. ``every`` fires again for each new occurrence."""
    cooldown_seconds: int = Field(default=0, ge=0, le=86_400)
    fire_if_already_true: bool = True
    """False waits for the condition to become true after the rule was made."""
    expires_at: AwareDatetime | None = None
    quiet: QuietHours | None = None
    """Inside it, an alert that isn't critical goes to the app's inbox only."""
    message: Message | None = None
    """Shown first in what is sent. It can hold placeholders such as ``{{ticker}}``."""

    @property
    def waits(self) -> bool:
        """Whether what is already true when the rule is made fires nothing."""
        crossing = isinstance(self.trigger, PriceLevel | IndicatorCondition) and (
            self.trigger.side not in ("above", "below")
        )
        return crossing or not self.fire_if_already_true

    @model_validator(mode="after")
    def _has_instrument(self) -> Self:
        if isinstance(self.trigger, DailyLoss):
            if self.instrument_id is not None:
                raise ValueError("a daily loss rule is about the account, not one instrument")
            if not self.fire_if_already_true:
                raise ValueError("a daily loss rule always fires when the loss is already there")
        elif self.instrument_id is None:
            if not isinstance(self.trigger, EventMatch):
                # Pydantic reports a ValueError only, not a TypeError.
                raise ValueError("this trigger needs an instrument_id")  # noqa: TRY004
            t = self.trigger
            if not (t.kinds or t.tags or t.keywords or t.min_severity):
                raise ValueError("an event rule for any instrument needs at least one filter")
        return self

    @model_validator(mode="after")
    def _can_fill_in(self) -> Self:
        if self.message is not None:
            check_message(
                self.message,
                self.trigger.kind,
                has_level=getattr(self.trigger, "level", None) is not None,
                has_instrument=self.instrument_id is not None,
            )
        return self
