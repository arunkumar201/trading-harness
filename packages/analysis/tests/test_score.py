from __future__ import annotations

import pytest
from analysis_support import bars, rising
from harness_analysis import score
from harness_analysis.daily import DailyState, DailyValues


def values(closes: list[float]) -> DailyValues:
    history = bars(closes)
    made = DailyState.prepare(history[:-1]).at(closes[-1], history[-1].high)
    assert made is not None
    return made


def test_steady_rise_reads_as_an_uptrend() -> None:
    reading = score.read(values(rising()), "normal")
    assert reading.trend == "up"
    assert reading.signal in ("buy", "strong_buy")
    assert any("stacked upward" in reason for reason in reading.reasons)


def test_steady_fall_is_never_a_buy() -> None:
    reading = score.read(values(rising(start=200.0, step=-0.5)), "light_down")
    assert reading.trend == "down"
    assert reading.signal not in ("buy", "strong_buy")


def test_a_jump_far_above_the_average_warns_not_to_chase() -> None:
    closes = [100.0] * 79 + [112.0]
    reading = score.read(values(closes), "heavy_up")
    assert reading.bias_pct > score.BIAS_LIMIT_PCT
    assert any("Don't chase" in risk for risk in reading.risks)


def test_unknown_volume_scales_the_other_points_to_100() -> None:
    v = values(rising())
    without = score.read(v, None).score
    with_normal = score.read(v, "normal").score  # normal volume is worth 10 of the 100
    assert without == min(100, round((with_normal - 10) * 100 / 85))


@pytest.mark.parametrize(
    ("points", "trend", "signal"),
    [
        (85, "strong_up", "strong_buy"),
        (85, "weak_up", "buy"),
        (65, "sideways", "wait"),
        (50, "down", "wait"),
        (65, "down", "strong_sell"),
        (10, "up", "strong_sell"),
        (30, "up", "sell"),
    ],
)
def test_the_trend_holds_back_the_score(points: int, trend: score.Trend, signal: str) -> None:
    assert score._gate(points, trend) == signal


@pytest.mark.parametrize(
    ("ratio", "change", "state"),
    [(1.5, 1, "heavy_up"), (2, -1, "heavy_down"), (0.7, -1, "light_down"), (1.0, 1, "normal")],
)
def test_volume_state(ratio: float, change: float, state: str) -> None:
    assert score.volume_state(ratio, change) == state
