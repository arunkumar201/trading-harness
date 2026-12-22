"""The constant-time figures must equal the whole-history formulas they replace."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from analysis_support import bars
from harness_analysis.daily import DailyState


def batch_rsi(close: pd.Series, period: int) -> float:
    change = close.diff().dropna().to_numpy()
    if len(change) < period or not change.any():
        return 50.0
    gain, loss = np.maximum(change, 0), np.maximum(-change, 0)
    avg_gain, avg_loss = gain[:period].mean(), loss[:period].mean()
    for g, down in zip(gain[period:], loss[period:], strict=True):
        avg_gain = (avg_gain * (period - 1) + g) / period
        avg_loss = (avg_loss * (period - 1) + down) / period
    return 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)


@pytest.mark.parametrize("length", [20, 23, 26, 59, 60, 61, 250])
def test_matches_whole_history_formulas(length: int) -> None:
    rng = np.random.default_rng(length)
    closes = np.round(500 * np.cumprod(1 + rng.normal(0, 0.02, length)), 2).tolist()
    history = bars(closes)
    values = DailyState.prepare(history[:-1]).at(closes[-1], history[-1].high)
    assert values is not None

    close = pd.Series(closes)
    for period, got in ((5, values.ma5), (10, values.ma10), (20, values.ma20)):
        assert got == pytest.approx(close.rolling(period).mean().iloc[-1])
    ma60 = close.rolling(60).mean().iloc[-1] if length >= 60 else values.ma20
    assert values.ma60 == pytest.approx(ma60)

    dif = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    dea = dif.ewm(span=9, adjust=False).mean()
    assert (values.previous_dif, values.dif) == pytest.approx((dif.iloc[-2], dif.iloc[-1]))
    assert (values.previous_dea, values.dea) == pytest.approx((dea.iloc[-2], dea.iloc[-1]))

    for period, got in ((6, values.rsi6), (12, values.rsi12), (24, values.rsi24)):
        assert got == pytest.approx(batch_rsi(close, period))
    assert values.high20 == pytest.approx(max(b.high for b in history[-20:]))

    if length >= 24:
        assert values.earlier_ma20 == pytest.approx(close.rolling(20).mean().iloc[-5])
    else:
        assert values.earlier_ma20 is None


def test_no_values_until_twenty_sessions() -> None:
    history = bars([100.0] * 18)
    state = DailyState.prepare(history)
    assert state is not None and state.at(100.0, 100.0) is None
    assert DailyState.prepare([]) is None
