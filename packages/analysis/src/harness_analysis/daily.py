"""Daily indicators that follow a live price without recomputing history.

Everything that depends only on finished sessions is worked out once by ``DailyState.prepare``.
``DailyState.at`` then adds today's unfinished candle in constant time, so every price update is
cheap. The formulas are those of daily_stock_analysis ``src/stock_analyzer.py`` (MIT): simple
moving averages, MACD from exponential averages seeded with the first close, and Wilder's RSI.

Figures here are floats: they are research readings, never money in an order or a ledger.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from harness.market import Bar

MIN_BARS = 20
RSI_PERIODS = (6, 12, 24)


@dataclass(frozen=True, slots=True)
class _Rsi:
    changes: int = 0
    gain: float = 0.0
    loss: float = 0.0
    moved: bool = False

    def step(self, change: float, period: int) -> _Rsi:
        n = self.changes + 1
        # A plain mean for the first ``period`` changes, then Wilder's smoothing.
        weight = min(n, period)
        return _Rsi(
            n,
            self.gain + (max(change, 0.0) - self.gain) / weight,
            self.loss + (max(-change, 0.0) - self.loss) / weight,
            self.moved or change != 0,
        )

    def value(self, period: int) -> float:
        if self.changes < period or not self.moved:
            return 50.0
        return 100.0 if self.loss == 0 else 100.0 - 100.0 / (1.0 + self.gain / self.loss)


@dataclass(frozen=True, slots=True)
class DailyValues:
    """Indicator values including today's candle. ``bars`` counts today."""

    bars: int
    price: float
    ma5: float
    ma10: float
    ma20: float
    ma60: float
    earlier_ma5: float | None
    earlier_ma20: float | None
    dif: float
    dea: float
    previous_dif: float
    previous_dea: float
    rsi6: float
    rsi12: float
    rsi24: float
    high20: float


@dataclass(frozen=True, slots=True)
class DailyState:
    bars: int
    previous_close: float
    sum4: float
    sum9: float
    sum19: float
    sum59: float
    earlier_ma5: float | None
    earlier_ma20: float | None
    ema12: float
    ema26: float
    dea: float
    rsi: tuple[_Rsi, _Rsi, _Rsi]
    high19: float
    prior_high20: float
    volume5: float

    @classmethod
    def prepare(cls, history: Sequence[Bar]) -> DailyState | None:
        """``history`` holds finished sessions, oldest first. None if it is empty."""
        if not history:
            return None
        closes = [bar.close for bar in history]
        ema12 = ema26 = closes[0]
        dea = 0.0
        rsi = [_Rsi() for _ in RSI_PERIODS]
        for i in range(1, len(closes)):
            ema12 += (closes[i] - ema12) * 2 / 13
            ema26 += (closes[i] - ema26) * 2 / 27
            dea += (ema12 - ema26 - dea) * 2 / 10
            change = closes[i] - closes[i - 1]
            rsi = [r.step(change, p) for r, p in zip(rsi, RSI_PERIODS, strict=True)]

        def earlier(period: int) -> float | None:
            # The average four finished sessions ago, to see whether the averages are spreading.
            window = closes[-(period + 3) : -3]
            return sum(window) / period if len(window) == period else None

        recent_volume = [bar.volume for bar in history[-5:]]
        return cls(
            bars=len(history),
            previous_close=closes[-1],
            sum4=sum(closes[-4:]),
            sum9=sum(closes[-9:]),
            sum19=sum(closes[-19:]),
            sum59=sum(closes[-59:]),
            earlier_ma5=earlier(5),
            earlier_ma20=earlier(20),
            ema12=ema12,
            ema26=ema26,
            dea=dea,
            rsi=(rsi[0], rsi[1], rsi[2]),
            high19=max(bar.high for bar in history[-19:]),
            prior_high20=max(bar.high for bar in history[-20:]),
            volume5=sum(recent_volume) / len(recent_volume),
        )

    def at(self, price: float, high: float) -> DailyValues | None:
        """Add today's candle. None until there are ``MIN_BARS`` sessions, today included."""
        bars = self.bars + 1
        if bars < MIN_BARS:
            return None
        ema12 = self.ema12 + (price - self.ema12) * 2 / 13
        ema26 = self.ema26 + (price - self.ema26) * 2 / 27
        dif = ema12 - ema26
        change = price - self.previous_close
        rsi6, rsi12, rsi24 = (
            r.step(change, p).value(p) for r, p in zip(self.rsi, RSI_PERIODS, strict=True)
        )
        ma20 = (self.sum19 + price) / 20
        return DailyValues(
            bars=bars,
            price=price,
            ma5=(self.sum4 + price) / 5,
            ma10=(self.sum9 + price) / 10,
            ma20=ma20,
            ma60=(self.sum59 + price) / 60 if bars >= 60 else ma20,
            earlier_ma5=self.earlier_ma5,
            earlier_ma20=self.earlier_ma20,
            dif=dif,
            dea=self.dea + (dif - self.dea) * 2 / 10,
            previous_dif=self.ema12 - self.ema26,
            previous_dea=self.dea,
            rsi6=rsi6,
            rsi12=rsi12,
            rsi24=rsi24,
            high20=max(self.high19, high),
        )
