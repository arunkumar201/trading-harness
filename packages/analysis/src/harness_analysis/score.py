"""The 0 to 100 technical score.

An English port of ``StockTrendAnalyzer`` in daily_stock_analysis (MIT, copyright 2026
ZhuLinsen): trend 30, distance from MA5 20, volume 15, support 10, MACD 15, RSI 10. When the
volume can't be judged, the other 85 points are scaled to 100.

It describes what prices have done. It is not a forecast and it is not advice.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from dsa_analysis.decision_scale import signal_key_for_score

from harness_analysis.daily import DailyValues

Trend = Literal["strong_up", "up", "weak_up", "sideways", "weak_down", "down", "strong_down"]
Signal = Literal["strong_buy", "buy", "wait", "sell", "strong_sell"]
VolumeState = Literal[
    "heavy_up", "heavy_down", "heavy", "light_up", "light_down", "light", "normal"
]
MacdState = Literal[
    "golden_cross_above_zero",
    "crossed_above_zero",
    "golden_cross",
    "death_cross",
    "crossed_below_zero",
    "bullish",
    "bearish",
    "neutral",
]
RsiState = Literal["overbought", "strong", "neutral", "weak", "oversold"]

VERSION = "1"
"""Change it with any rule or point below. Scores of two versions are never one series."""

# The bands are named after buying and selling, as in the original. People read these words
# instead: the score reads past prices, so it must not sound like advice.
SIGNAL_WORDS: dict[Signal, str] = {
    "strong_buy": "strong up reading",
    "buy": "up reading",
    "wait": "no clear reading",
    "sell": "down reading",
    "strong_sell": "strong down reading",
}

BIAS_LIMIT_PCT = 5.0
SUPPORT_TOLERANCE = 0.02

_TREND_POINTS: dict[Trend, int] = {
    "strong_up": 30,
    "up": 26,
    "weak_up": 18,
    "sideways": 12,
    "weak_down": 8,
    "down": 4,
    "strong_down": 0,
}
_VOLUME_POINTS: dict[VolumeState, int] = {
    "light_down": 15,  # a quiet pullback
    "heavy_up": 12,
    "normal": 10,
    "heavy": 10,
    "light": 10,
    "light_up": 6,
    "heavy_down": 0,
}
_MACD_POINTS: dict[MacdState, int] = {
    "golden_cross_above_zero": 15,
    "golden_cross": 12,
    "crossed_above_zero": 10,
    "bullish": 8,
    "neutral": 8,
    "bearish": 2,
    "crossed_below_zero": 0,
    "death_cross": 0,
}
_RSI_POINTS: dict[RsiState, int] = {
    "oversold": 10,
    "strong": 8,
    "neutral": 5,
    "weak": 3,
    "overbought": 0,
}


@dataclass(frozen=True, slots=True)
class Reading:
    score: int
    signal: Signal
    trend: Trend
    bias_pct: float
    macd: MacdState
    rsi: RsiState
    support: tuple[float, ...]
    resistance: tuple[float, ...]
    reasons: tuple[str, ...]
    risks: tuple[str, ...]


def volume_state(ratio: float, change: float) -> VolumeState:
    if ratio >= 1.5:
        return "heavy_up" if change > 0 else "heavy_down" if change < 0 else "heavy"
    if ratio <= 0.7:
        return "light_up" if change > 0 else "light_down" if change < 0 else "light"
    return "normal"


def _trend(v: DailyValues) -> Trend:
    if v.ma5 > v.ma10 > v.ma20:
        spread = (v.ma5 - v.ma20) / v.ma20 * 100
        earlier = 0.0
        if v.earlier_ma5 is not None and v.earlier_ma20 is not None:
            earlier = (v.earlier_ma5 - v.earlier_ma20) / v.earlier_ma20 * 100
        return "strong_up" if spread > earlier and spread > 5 else "up"
    if v.ma5 > v.ma10 and v.ma10 <= v.ma20:
        return "weak_up"
    if v.ma5 < v.ma10 < v.ma20:
        spread = (v.ma20 - v.ma5) / v.ma5 * 100
        earlier = 0.0
        if v.earlier_ma5 is not None and v.earlier_ma20 is not None:
            earlier = (v.earlier_ma20 - v.earlier_ma5) / v.earlier_ma5 * 100
        return "strong_down" if spread > earlier and spread > 5 else "down"
    if v.ma5 < v.ma10 and v.ma10 >= v.ma20:
        return "weak_down"
    return "sideways"


def _macd(v: DailyValues) -> MacdState:
    if v.bars < 26:
        return "neutral"
    before, now = v.previous_dif - v.previous_dea, v.dif - v.dea
    golden = before <= 0 < now
    if golden and v.dif > 0:
        return "golden_cross_above_zero"
    if v.previous_dif <= 0 < v.dif:
        return "crossed_above_zero"
    if golden:
        return "golden_cross"
    if before >= 0 > now:
        return "death_cross"
    if v.previous_dif >= 0 > v.dif:
        return "crossed_below_zero"
    if v.dif > 0 and v.dea > 0:
        return "bullish"
    if v.dif < 0 and v.dea < 0:
        return "bearish"
    return "neutral"


def _rsi(v: DailyValues) -> RsiState:
    if v.bars < 24:
        return "neutral"
    if v.rsi12 > 70:
        return "overbought"
    if v.rsi12 > 60:
        return "strong"
    if v.rsi12 >= 40:
        return "neutral"
    return "weak" if v.rsi12 >= 30 else "oversold"


def _gate(score: int, trend: Trend) -> Signal:
    """The score's band, held back when the trend does not agree."""
    band = signal_key_for_score(score)
    buyish = band in ("strong_buy", "buy")
    if band == "strong_buy" and trend in ("strong_up", "up"):
        return "strong_buy"
    if buyish and trend in ("strong_up", "up", "weak_up"):
        return "buy"
    if (buyish and trend in ("sideways", "weak_down")) or band == "watch":
        return "wait"
    if band == "sell" or trend in ("down", "strong_down"):
        return "strong_sell"
    return "sell"


def read(v: DailyValues, volume: VolumeState | None) -> Reading:
    reasons: list[str] = []
    risks: list[str] = []
    trend = _trend(v)
    score = _TREND_POINTS[trend]
    if trend in ("strong_up", "up"):
        reasons.append("Averages are stacked upward (MA5 above MA10 above MA20).")
    elif trend in ("down", "strong_down"):
        risks.append("Averages are stacked downward.")

    price = v.price
    bias = (price - v.ma5) / v.ma5 * 100
    wide_limit = BIAS_LIMIT_PCT * 1.5 if trend == "strong_up" else BIAS_LIMIT_PCT
    if -3 < bias < 0:
        score += 20
        reasons.append(f"Price is {abs(bias):.1f}% under MA5, a small pullback.")
    elif -5 < bias <= -3:
        score += 16
        reasons.append(f"Price is {abs(bias):.1f}% under MA5. Watch whether it holds.")
    elif bias <= -5:
        score += 8
        risks.append(f"Price is {abs(bias):.1f}% under MA5 and may be breaking down.")
    elif bias < 2:
        score += 18
        reasons.append(f"Price is close to MA5 ({bias:+.1f}%).")
    elif bias < BIAS_LIMIT_PCT:
        score += 14
        reasons.append(f"Price is a little above MA5 ({bias:+.1f}%).")
    elif BIAS_LIMIT_PCT < bias <= wide_limit:
        score += 10
        reasons.append(f"Price is {bias:.1f}% above MA5 in a strong trend.")
    else:
        score += 4
        risks.append(f"Price is {bias:.1f}% above MA5. That is stretched.")

    if volume is not None:
        score += _VOLUME_POINTS[volume]
        if volume == "light_down":
            reasons.append("The fall comes on light volume.")
        elif volume == "heavy_down":
            risks.append("The fall comes on heavy volume.")

    support: list[float] = []
    for name, level in (("MA5", v.ma5), ("MA10", v.ma10)):
        if level <= price <= level * (1 + SUPPORT_TOLERANCE):
            score += 5
            support.append(level)
            reasons.append(f"Price is holding just above {name}.")
    if price >= v.ma20:
        support.append(v.ma20)

    macd = _macd(v)
    score += _MACD_POINTS[macd]
    if v.bars < 26:
        risks.append("MACD needs 26 sessions of history.")
    elif macd in ("golden_cross_above_zero", "golden_cross", "crossed_above_zero"):
        reasons.append("MACD has just turned up.")
    elif macd in ("death_cross", "crossed_below_zero"):
        risks.append("MACD has just turned down.")

    rsi = _rsi(v)
    score += _RSI_POINTS[rsi]
    if rsi == "overbought":
        risks.append(f"RSI is {v.rsi12:.0f}, which is overbought.")
    elif rsi == "oversold":
        reasons.append(f"RSI is {v.rsi12:.0f}, which is oversold.")

    if volume is None:
        score = min(100, round(score * 100 / 85))
    return Reading(
        score=score,
        signal=_gate(score, trend),
        trend=trend,
        bias_pct=bias,
        macd=macd,
        rsi=rsi,
        support=tuple(support),
        resistance=(v.high20,) if v.high20 > price else (),
        reasons=tuple(reasons),
        risks=tuple(risks),
    )
