"""One small check per trigger kind. Each answers "is the condition true right now?".

Checks run on every quote, so they keep only what they need and write text only when asked.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import Enum, auto
from typing import Any, Protocol

from ..calendar import Session
from ..types import MAX_ONE_DAY_GAP, Quote
from .bars import Bar, BarBuilder
from .indicators import build, build_slow
from .rules import IndicatorCondition, PercentMove, PriceLevel, Side, StaleFeed, VolumeJump

_HUNDRED = Decimal(100)
_JUMP_NOTE = " (a jump this big can be a split or bonus)"
_REARM_SHARE = Decimal("0.8")
"""A percent move must fall back to 80 percent of its threshold before it counts as over."""


class Verdict(Enum):
    UNKNOWN = auto()
    """Not enough good data to say."""
    ACTIVE = auto()
    NEAR = auto()
    """Not true, but too close to the threshold to call the last occurrence over."""
    CLEAR = auto()


class Check(Protocol):
    daily: bool
    """True when a condition that holds on two days is two occurrences."""
    flips: bool
    """True when the change from ACTIVE to CLEAR is an occurrence too, not only the way back."""

    def on_quote(self, quote: Quote, session: Session) -> Verdict: ...

    def describe(self) -> tuple[str, dict[str, Any]]:
        """What was seen at the last evaluation: a phrase for the title, and the figures."""
        ...


class BarCheck(Protocol):
    """A check that also needs closed bars."""

    def on_bar(self, bar: Bar, missing: int, session_day: date) -> Verdict:
        """``missing`` is the number of bars lost since the one before."""
        ...


def rupees(value: Decimal) -> str:
    return f"₹{value:,.2f}"


def _upwards(side: Side) -> bool:
    """Whether the condition is true above the level. For ``crossing`` that is the upper side."""
    return side in ("above", "crossing_up", "crossing")


class PriceLevelCheck:
    daily = False

    def __init__(self, trigger: PriceLevel) -> None:
        self.flips = trigger.side == "crossing"
        self._crossing = trigger.side not in ("above", "below")
        self._above = _upwards(trigger.side)
        self._level = trigger.level
        distance = trigger.level * trigger.rearm_pct / _HUNDRED
        self._clear = trigger.level - distance if self._above else trigger.level + distance
        self._price = Decimal(0)
        self._previous: Decimal | None = None

    def holds(self, price: Decimal | None) -> bool:
        if price is None:
            return False
        return price >= self._level if self._above else price <= self._level

    def on_quote(self, quote: Quote, session: Session) -> Verdict:
        price = self._price = quote.price
        self._previous = quote.prev_close
        if self.holds(price):
            return Verdict.ACTIVE
        if self.flips:
            return Verdict.CLEAR
        cleared = price <= self._clear if self._above else price >= self._clear
        return Verdict.CLEAR if cleared else Verdict.NEAR

    def describe(self) -> tuple[str, dict[str, Any]]:
        if self._crossing:
            up = self.holds(self._price) if self.flips else self._above
            text = f"{'rose' if up else 'fell'} to {rupees(self._price)}, crossing"
            text += f" {rupees(self._level)}"
        else:
            side = "at or above" if self._above else "at or below"
            text = f"is at {rupees(self._price)}, {side} {rupees(self._level)}"
        if any(
            other is not None and other > 0 and abs(self._price / other - 1) > MAX_ONE_DAY_GAP
            for other in (self._level, self._previous)
        ):
            text += _JUMP_NOTE
        return text, {
            "price": str(self._price),
            "level": str(self._level),
        }


class _PercentCheck:
    """Shared comparison for the two kinds of percent move. Moves are in percent."""

    daily = True
    flips = False

    def __init__(self, trigger: PercentMove, since: str) -> None:
        self._up = trigger.direction != "down"
        self._down = trigger.direction != "up"
        self._pct = trigger.pct
        self._clear = trigger.pct * _REARM_SHARE
        self._since = since
        self._move = Decimal(0)
        self._price = Decimal(0)

    def _judge(self, price: Decimal, low: Decimal, high: Decimal) -> Verdict:
        self._price = price
        rise = (price / low - 1) * _HUNDRED if self._up else Decimal(0)
        fall = (1 - price / high) * _HUNDRED if self._down else Decimal(0)
        size = max(rise, fall)
        self._move = rise if rise >= fall else -fall
        if size >= self._pct:
            return Verdict.ACTIVE
        return Verdict.CLEAR if size < self._clear else Verdict.NEAR

    def describe(self) -> tuple[str, dict[str, Any]]:
        way = "up" if self._move > 0 else "down"
        text = f"is {way} {abs(self._move):.2f}% {self._since}, at {rupees(self._price)}"
        if abs(self._move) > MAX_ONE_DAY_GAP * _HUNDRED:
            text += _JUMP_NOTE
        return text, {
            "price": str(self._price),
            "move_pct": f"{self._move:.4f}",
            "threshold_pct": str(self._pct),
        }


class DayMoveCheck(_PercentCheck):
    def __init__(self, trigger: PercentMove) -> None:
        super().__init__(trigger, "from the previous close")

    def on_quote(self, quote: Quote, session: Session) -> Verdict:
        previous = quote.prev_close
        if previous is None or not previous.is_finite() or previous <= 0:
            return Verdict.UNKNOWN
        return self._judge(quote.price, previous, previous)


class WindowMoveCheck(_PercentCheck):
    """Compares the price with the lowest and highest price inside the window.

    Two monotonic queues keep both extremes at hand, so the cost doesn't grow with the window.
    Only prices from the window and the same session are used, so a feed outage or the night can't
    look like a sudden move.
    """

    def __init__(self, trigger: PercentMove) -> None:
        seconds = trigger.window_seconds or 0
        since = f"in {seconds // 60} min" if seconds % 60 == 0 else f"in {seconds} s"
        super().__init__(trigger, since)
        self._window = timedelta(seconds=seconds)
        self._lows: deque[tuple[datetime, Decimal]] = deque()
        self._highs: deque[tuple[datetime, Decimal]] = deque()
        self._day: date | None = None
        self._since_at: datetime | None = None

    def on_quote(self, quote: Quote, session: Session) -> Verdict:
        at, price = quote.exchange_ts, quote.price
        lows, highs = self._lows, self._highs
        if session.day != self._day:
            lows.clear()
            highs.clear()
            self._day, self._since_at = session.day, at
        oldest = at - self._window
        while lows and lows[0][0] < oldest:
            lows.popleft()
        while highs and highs[0][0] < oldest:
            highs.popleft()
        while lows and lows[-1][1] >= price:
            lows.pop()
        while highs and highs[-1][1] <= price:
            highs.pop()
        lows.append((at, price))
        highs.append((at, price))
        verdict = self._judge(price, lows[0][1], highs[0][1])
        if verdict is Verdict.CLEAR and at - (self._since_at or at) < self._window:
            # Just started: a move from before a restart may still be going on.
            return Verdict.NEAR
        return verdict


class VolumeCheck:
    daily = True
    flips = False

    def __init__(self, trigger: VolumeJump, builder: BarBuilder) -> None:
        self._trigger = trigger
        self._multiple = trigger.multiple
        self._builder = builder
        self._volumes: deque[int] = deque(maxlen=trigger.lookback_bars)
        self._day: date | None = None
        self._limit: float | None = None
        self._last_bar_calm = False
        self._volume = 0

    def on_quote(self, quote: Quote, session: Session) -> Verdict:
        if session.day != self._day:
            self._start_day(session.day)
        volume = self._builder.volume
        if self._limit is None or volume is None:
            return Verdict.UNKNOWN
        self._volume = volume
        if volume >= self._limit:
            return Verdict.ACTIVE
        return Verdict.CLEAR if self._last_bar_calm else Verdict.NEAR

    def on_bar(self, bar: Bar, missing: int, session_day: date) -> Verdict:
        if session_day != self._day:
            self._start_day(session_day)
        if bar.volume is not None:
            if self._limit is not None:
                self._last_bar_calm = bar.volume < self._limit
            self._volumes.append(bar.volume)
            mean = sum(self._volumes) / len(self._volumes)
            enough = len(self._volumes) >= self._trigger.min_bars and mean > 0
            self._limit = mean * self._multiple if enough else None
        return Verdict.UNKNOWN  # Judged on quotes, so that a jump shows before its bar closes.

    def _start_day(self, day: date) -> None:
        self._day, self._limit, self._last_bar_calm = day, None, False
        self._volumes.clear()

    def describe(self) -> tuple[str, dict[str, Any]]:
        average = (self._limit or 0) / self._multiple
        times = self._volume / average if average else 0
        text = f"traded {self._volume:,} shares in this {self._trigger.interval.value} bar"
        return f"{text}, {times:.1f} times the recent average", {
            "volume": self._volume,
            "interval": self._trigger.interval.value,
            "average_volume": round(average, 2),
            "multiple": self._multiple,
        }


class DayVolumeCheck:
    """A whole day's volume against the average of the sessions before it."""

    daily = True
    flips = False

    def __init__(self, trigger: VolumeJump) -> None:
        self._trigger = trigger
        self._volume = 0
        self.past: Sequence[int] = ()
        """The volumes of the sessions before, oldest first. The engine sets them."""

    @property
    def _average(self) -> float:
        recent = self.past[-self._trigger.lookback_bars :]
        return sum(recent) / len(recent) if len(recent) >= self._trigger.min_bars else 0.0

    def on_quote(self, quote: Quote, session: Session) -> Verdict:
        average = self._average
        if quote.day_volume is None or average <= 0:
            return Verdict.UNKNOWN
        self._volume = quote.day_volume
        jumped = self._volume >= average * self._trigger.multiple
        return Verdict.ACTIVE if jumped else Verdict.CLEAR

    def describe(self) -> tuple[str, dict[str, Any]]:
        average = self._average
        days = min(len(self.past), self._trigger.lookback_bars)
        times = self._volume / average
        text = f"traded {self._volume:,} shares, {times:.1f} times the average of the"
        return f"{text} {days} sessions before", {
            "volume": self._volume,
            "interval": self._trigger.interval.value,
            "average_volume": round(average, 2),
            "multiple": self._trigger.multiple,
        }


class StaleCheck:
    """A price arriving ends an outage. The engine's tick says when one has begun."""

    daily = True
    flips = False

    def __init__(self, trigger: StaleFeed) -> None:
        self.limit = timedelta(seconds=trigger.seconds)

    def on_quote(self, quote: Quote, session: Session) -> Verdict:
        return Verdict.CLEAR

    def describe(self) -> tuple[str, dict[str, Any]]:
        seconds = int(self.limit.total_seconds())
        return f"has had no price for over {seconds} s", {"quiet_seconds": seconds}


_NAMES = {
    "macd_histogram": "MACD histogram",
    "bollinger_upper": "upper Bollinger band",
    "bollinger_lower": "lower Bollinger band",
}


class IndicatorCheck:
    daily = False

    MAX_MISSING_BARS = 2
    """With more bars lost than this, the indicator starts over instead of bridging the hole."""

    def __init__(self, trigger: IndicatorCondition) -> None:
        self._trigger = trigger
        self.flips = trigger.side == "crossing"
        self._above = _upwards(trigger.side)
        self._indicator = build(trigger)
        self._slow = build_slow(trigger)
        self._value: float | None = None
        self._line = 0.0
        """What the slower average was, when there is one."""
        self._higher = False
        self._close = Decimal(0)

    @property
    def warmup(self) -> int:
        return max(self._indicator.warmup, self._slow.warmup if self._slow else 0)

    def on_quote(self, quote: Quote, session: Session) -> Verdict:
        return Verdict.UNKNOWN

    def on_bar(self, bar: Bar, missing: int, session_day: date) -> Verdict:
        if missing > self.MAX_MISSING_BARS:
            self._indicator, self._slow = build(self._trigger), build_slow(self._trigger)
        self._close = bar.close
        value = self._value = self._indicator.update(float(bar.close))
        line = self._slow.update(float(bar.close)) if self._slow else 0.0
        if value is None or line is None:
            return Verdict.UNKNOWN
        self._line = line
        level = self._trigger.level
        if self._slow is not None:
            difference = value - line
        else:
            difference = float(bar.close) - value if level is None else value - level
        if self.flips and difference == 0:
            return Verdict.NEAR  # On the line is on neither side of it.
        self._higher = difference > 0
        active = difference > 0 if self._above else difference < 0
        return Verdict.ACTIVE if active else Verdict.CLEAR

    def describe(self) -> tuple[str, dict[str, Any]]:
        t, value = self._trigger, self._value or 0.0
        name = _NAMES.get(t.indicator, t.indicator.upper())
        if t.indicator != "macd_histogram":
            name += f"({t.period})"
        side = "above" if self._higher else "below"
        if t.side not in ("above", "below"):
            side = f"crossing {side}"
        figures: dict[str, Any] = {} if t.level is None else {"level": f"{t.level:g}"}
        if t.slow_period is not None:
            text = f"has a {t.interval.value} {name} of {value:,.2f}, {side} its"
            text += f" {t.indicator.upper()}({t.slow_period}) of {self._line:,.2f}"
            figures["slow_value"] = round(self._line, 6)
        elif t.level is None:
            text = f"closed a {t.interval.value} bar at {rupees(self._close)}, {side} its {name}"
            text += f" of {value:,.2f}"
        else:
            text = f"has a {t.interval.value} {name} of {value:.2f}, {side} {t.level:g}"
        return text, {
            **figures,
            "indicator": t.indicator,
            "value": round(value, 6),
            "close": str(self._close),
            "interval": t.interval.value,
        }
