"""Streaming indicators. An update returns None until there is enough history."""

from __future__ import annotations

from collections import deque
from statistics import mean, pstdev
from typing import Protocol

from .rules import IndicatorCondition


class Indicator(Protocol):
    warmup: int
    """Closed bars worth loading so that the value settles."""

    def update(self, close: float) -> float | None: ...


class Sma:
    def __init__(self, period: int) -> None:
        self.warmup = period
        self._values: deque[float] = deque(maxlen=period)

    def update(self, close: float) -> float | None:
        self._values.append(close)
        # Summed afresh: a running total picks up rounding error over a long session.
        full = len(self._values) == self._values.maxlen
        return sum(self._values) / len(self._values) if full else None


class Ema:
    """Seeded with the simple average of the first ``period`` closes."""

    def __init__(self, period: int) -> None:
        self.warmup = period * 5
        self._alpha = 2 / (period + 1)
        self._seed = Sma(period)
        self._value: float | None = None

    def update(self, close: float) -> float | None:
        if self._value is None:
            self._value = self._seed.update(close)
        else:
            self._value += self._alpha * (close - self._value)
        return self._value


class Rsi:
    """Wilder's RSI."""

    def __init__(self, period: int) -> None:
        self.warmup = period * 10
        self._period = period
        self._previous: float | None = None
        self._changes = 0
        self._gain = 0.0
        self._loss = 0.0

    def update(self, close: float) -> float | None:
        previous, self._previous = self._previous, close
        if previous is None:
            return None
        gain, loss = max(close - previous, 0.0), max(previous - close, 0.0)
        self._changes += 1
        n = min(self._changes, self._period)
        # A plain mean for the first ``period`` changes, then Wilder's smoothing.
        self._gain += (gain - self._gain) / n
        self._loss += (loss - self._loss) / n
        if self._changes < self._period:
            return None
        total = self._gain + self._loss
        return 50.0 if total == 0 else 100 * self._gain / total


class MacdHistogram:
    """MACD line (12, 26) minus its signal line (9)."""

    def __init__(self) -> None:
        self._fast, self._slow, self._signal = Ema(12), Ema(26), Ema(9)
        self.warmup = 26 * 5 + 9

    def update(self, close: float) -> float | None:
        fast, slow = self._fast.update(close), self._slow.update(close)
        if fast is None or slow is None:
            return None
        line = fast - slow
        signal = self._signal.update(line)
        return None if signal is None else line - signal


class Bollinger:
    """The average of ``period`` closes, plus ``width`` times their standard deviation."""

    def __init__(self, period: int, width: float) -> None:
        self.warmup = period
        self._width = width
        self._values: deque[float] = deque(maxlen=period)

    def update(self, close: float) -> float | None:
        self._values.append(close)
        if len(self._values) != self._values.maxlen:
            return None
        return mean(self._values) + self._width * pstdev(self._values)


def build_slow(condition: IndicatorCondition) -> Indicator | None:
    """The slower average that this one is compared with, if any."""
    if condition.slow_period is None:
        return None
    return (Sma if condition.indicator == "sma" else Ema)(condition.slow_period)


def build(condition: IndicatorCondition) -> Indicator:
    match condition.indicator:
        case "rsi":
            return Rsi(condition.period)
        case "sma":
            return Sma(condition.period)
        case "ema":
            return Ema(condition.period)
        case "macd_histogram":
            return MacdHistogram()
        case "bollinger_upper":
            return Bollinger(condition.period, 2)
        case "bollinger_lower":
            return Bollinger(condition.period, -2)
