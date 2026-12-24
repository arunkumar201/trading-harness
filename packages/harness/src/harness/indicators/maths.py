"""The formulas. Each takes and returns arrays of bars x stocks, NaN until there is enough history.

No value uses a later bar. Averages start as the web app's chart does: an exponential one from the
plain mean of its first ``length`` values.
"""

from __future__ import annotations

from typing import Any, cast

import numpy as np
import pandas as pd

from harness.indicators.bars import Array, Bars, Period, days_of, period_of


def _rolling(x: Array, length: int) -> Any:
    return pd.DataFrame(x).rolling(length)


def _divide(top: Array, bottom: Array, flat: float) -> Array:
    """``flat`` where the bottom is 0, such as an RSI of prices that never moved."""
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(bottom == 0, np.where(np.isnan(top), np.nan, flat), top / bottom)


def before(x: Array, bars: int = 1) -> Array:
    """What it was ``bars`` earlier."""
    out = np.full(x.shape, np.nan)
    if bars < len(x):
        out[bars:] = x[: len(x) - bars]
    return out


def highest(x: Array, length: int) -> Array:
    return cast("Array", _rolling(x, length).max().to_numpy())


def lowest(x: Array, length: int) -> Array:
    return cast("Array", _rolling(x, length).min().to_numpy())


def total(x: Array, length: int) -> Array:
    return cast("Array", _rolling(x, length).sum().to_numpy())


def deviation(x: Array, length: int) -> Array:
    """Of the whole window, not of a sample."""
    return cast("Array", _rolling(x, length).std(ddof=0).to_numpy())


def sma(x: Array, length: int) -> Array:
    return cast("Array", _rolling(x, length).mean().to_numpy())


def _smooth(x: Array, length: int, alpha: float) -> Array:
    known = np.isfinite(x)
    seed = np.argmax(known, axis=0) + length - 1
    usable = np.flatnonzero(known.any(axis=0) & (seed < len(x)))
    start = np.where(np.arange(len(x))[:, None] < seed, np.nan, x)
    start[seed[usable], usable] = sma(x, length)[seed[usable], usable]
    return cast("Array", pd.DataFrame(start).ewm(alpha=alpha, adjust=False).mean().to_numpy())


def ema(x: Array, length: int) -> Array:
    return _smooth(x, length, 2 / (length + 1))


def wilder(x: Array, length: int) -> Array:
    """Wilder's smoothing, which RSI, ATR and ADX use."""
    return _smooth(x, length, 1 / length)


def wma(x: Array, length: int) -> Array:
    """The newest value counts ``length`` times, the oldest once."""
    out = np.full(x.shape, np.nan)
    if len(x) >= length:
        out[length - 1 :] = 0.0
        for ago in range(length):
            out[length - 1 :] += (length - ago) * x[length - 1 - ago : len(x) - ago]
    return cast("Array", out / (length * (length + 1) / 2))


def hull(x: Array, length: int) -> Array:
    return wma(2 * wma(x, max(length // 2, 1)) - wma(x, length), int(length**0.5))


def rsi(x: Array, length: int) -> Array:
    change = x - before(x)
    gain, loss = wilder(np.maximum(change, 0), length), wilder(np.maximum(-change, 0), length)
    return _divide(100 * gain, gain + loss, 50.0)


def macd(x: Array, fast: int, slow: int, signal: int) -> tuple[Array, Array, Array]:
    line = ema(x, fast) - ema(x, slow)
    average = ema(line, signal)
    return line, average, line - average


def bollinger(x: Array, length: int, width: float) -> tuple[Array, Array, Array, Array, Array]:
    middle, reach = sma(x, length), width * deviation(x, length)
    percent = _divide(x - middle + reach, 2 * reach, np.nan)
    return middle, middle + reach, middle - reach, percent, _divide(200 * reach, middle, np.nan)


def true_range(bars: Bars) -> Array:
    """The first bar has no earlier close, so there it is the high less the low."""
    last = before(bars.close)
    away = np.fmax(np.abs(bars.high - last), np.abs(bars.low - last))
    return cast("Array", np.fmax(bars.high - bars.low, away))


def atr(bars: Bars, length: int) -> Array:
    return wilder(true_range(bars), length)


def adx(bars: Bars, length: int, smoothing: int) -> tuple[Array, Array, Array]:
    up, down = bars.high - before(bars.high), before(bars.low) - bars.low
    rise = np.where((up > down) & (up > 0), up, np.where(np.isnan(up), np.nan, 0.0))
    fall = np.where((down > up) & (down > 0), down, np.where(np.isnan(down), np.nan, 0.0))
    reach = wilder(np.where(np.isnan(up), np.nan, true_range(bars)), length)
    plus = _divide(100 * wilder(rise, length), reach, 0.0)
    minus = _divide(100 * wilder(fall, length), reach, 0.0)
    apart = _divide(100 * np.abs(plus - minus), plus + minus, 0.0)
    return wilder(apart, smoothing), plus, minus


def stochastic(bars: Bars, length: int, smooth: int, signal: int) -> tuple[Array, Array]:
    top, bottom = highest(bars.high, length), lowest(bars.low, length)
    line = sma(_divide(100 * (bars.close - bottom), top - bottom, 50.0), smooth)
    return line, sma(line, signal)


def williams_r(bars: Bars, length: int) -> Array:
    top, bottom = highest(bars.high, length), lowest(bars.low, length)
    return _divide(100 * (bars.close - top), top - bottom, -50.0)


def cci(x: Array, length: int) -> Array:
    mean = sma(x, length)
    away = np.full(x.shape, np.nan)
    if len(x) >= length:
        away[length - 1 :] = 0.0
        for ago in range(length):
            away[length - 1 :] += np.abs(x[length - 1 - ago : len(x) - ago] - mean[length - 1 :])
    return _divide(x - mean, 0.015 * away / length, 0.0)


def roc(x: Array, length: int) -> Array:
    old = before(x, length)
    return _divide(100 * (x - old), old, np.nan)


def supertrend(bars: Bars, length: int, factor: float) -> tuple[Array, Array]:
    """The line, and 1 while it is under the price or -1 while it is over it."""
    middle, reach = (bars.high + bars.low) / 2, factor * atr(bars, length)
    lower, upper, close = middle - reach, middle + reach, bars.close
    line, trend = np.full(close.shape, np.nan), np.full(close.shape, np.nan)
    for i in range(1, len(close)):
        # A band only moves towards the price, until the price has closed beyond it. On a stock's
        # first bar the band before it is NaN, and every comparison with NaN is false.
        held = close[i - 1] >= lower[i - 1]
        lower[i] = np.where(held, np.fmax(lower[i], lower[i - 1]), lower[i])
        held = close[i - 1] <= upper[i - 1]
        upper[i] = np.where(held, np.fmin(upper[i], upper[i - 1]), upper[i])
        rising = np.where(trend[i - 1] == 1, close[i] >= lower[i], close[i] > upper[i])
        known = np.isfinite(lower[i])
        trend[i] = np.where(known, np.where(rising, 1.0, -1.0), np.nan)
        line[i] = np.where(known, np.where(rising, lower[i], upper[i]), np.nan)
    return line, trend


def obv(bars: Bars) -> Array:
    """Counts from the stock's first bar, so only its moves mean something, not its level."""
    signed = np.sign(np.nan_to_num(bars.close - before(bars.close))) * np.nan_to_num(bars.volume)
    return np.where(np.isfinite(bars.close), np.cumsum(signed, axis=0), np.nan)


def mfi(bars: Bars, length: int) -> Array:
    price = (bars.high + bars.low + bars.close) / 3
    change, flow = price - before(price), price * bars.volume
    known = np.isfinite(change)
    gain = total(np.where(known, np.where(change > 0, flow, 0.0), np.nan), length)
    loss = total(np.where(known, np.where(change < 0, flow, 0.0), np.nan), length)
    return _divide(100 * gain, gain + loss, 50.0)


def vwap(bars: Bars, anchor: Period) -> Array:
    """Starts again with each period."""
    price = (bars.high + bars.low + bars.close) / 3
    keys = period_of(bars.days, anchor)
    starts = np.vstack([np.ones((1, keys.shape[1]), dtype=bool), keys[1:] != keys[:-1]])

    def since_start(x: Array) -> Array:
        grown = np.cumsum(np.nan_to_num(x), axis=0)
        # The sum before the period. It never falls, so the largest so far is the newest one.
        base = np.maximum.accumulate(np.where(starts, np.nan_to_num(before(grown)), 0.0), axis=0)
        return cast("Array", grown - base)

    value = _divide(since_start(price * bars.volume), since_start(bars.volume), np.nan)
    return np.where(np.isfinite(bars.close), value, np.nan)


def ichimoku(
    bars: Bars, conversion: int, base: int, span: int, displacement: int
) -> tuple[Array, Array, Array, Array, Array, Array]:
    """Conversion, base, the two edges of the cloud at this bar, and the two that this bar adds
    ``displacement - 1`` bars ahead."""

    def middle(length: int) -> Array:
        return cast("Array", (highest(bars.high, length) + lowest(bars.low, length)) / 2)

    quick, steady, slow = middle(conversion), middle(base), middle(span)
    lead = (quick + steady) / 2
    ago = displacement - 1
    return quick, steady, before(lead, ago), before(slow, ago), lead, slow


def pivots(bars: Bars, method: str, period: Period) -> tuple[Array, ...]:
    """Pivot, three resistances and three supports, from the whole period before each bar's own."""
    days = period_of(days_of(bars.daily["close"].index), period)
    known = np.unique(days)
    place = np.searchsorted(known, period_of(bars.days, period), side="left") - 1

    def previous(values: pd.DataFrame) -> Array:
        filled = values.ffill().to_numpy()  # a stock that sat out a period keeps the one before
        found = np.take_along_axis(filled, np.maximum(place, 0), axis=0)
        return np.where((place >= 0) & np.isfinite(bars.close), found, np.nan)

    high = previous(bars.daily["high"].groupby(days).max())
    low = previous(bars.daily["low"].groupby(days).min())
    close = previous(bars.daily["close"].groupby(days).last())
    pivot, reach = (high + low + close) / 3, high - low
    if method == "fibonacci":
        steps = [ratio * reach for ratio in (0.382, 0.618, 1.0)]
        return (pivot, *(pivot + s for s in steps), *(pivot - s for s in steps))
    return (
        pivot,
        *(2 * pivot - low, pivot + reach, 2 * pivot + high - 2 * low),
        *(2 * pivot - high, pivot - reach, 2 * pivot - 2 * high + low),
    )
