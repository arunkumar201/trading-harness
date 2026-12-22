"""Generous limits, so that only a real slowdown fails. README.md has measured figures."""

from __future__ import annotations

from time import perf_counter

from analysis_support import bars, quote, rising
from harness_analysis import LiveAnalysisEngine

NAMES = [f"NSE:S{i}" for i in range(500)]


def test_a_price_update_and_a_view_stay_cheap() -> None:
    engine = LiveAnalysisEngine()
    history = bars(rising(250))
    for name in NAMES:
        engine.load(name, history)
    for name in NAMES:
        engine.on_quote(quote("09:15:00", 224.0, name=name, seq=1))
        engine.view(name)

    started = perf_counter()
    for seq in range(2, 12):
        for name in NAMES:
            assert engine.on_quote(quote("09:15:30", 224.0 + seq / 10, name=name, seq=seq))
    per_quote = (perf_counter() - started) / (10 * len(NAMES))
    assert per_quote < 0.001

    started = perf_counter()
    for name in NAMES:
        engine.view(name)
    assert (perf_counter() - started) / len(NAMES) < 0.002
