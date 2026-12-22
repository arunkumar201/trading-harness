"""Strategies that peek must be caught, and honest ones must not be."""

from collections.abc import Mapping
from datetime import date

import numpy as np
import pandas as pd
import pytest
from harness import research
from harness.market import MarketDataProvider, SyntheticProvider
from harness.research import BacktestSpec
from harness.testing import FrameProvider, frame
from harness_backtest import RankedStrategy, check_lookahead
from harness_backtest.canary import ScrambledFuture

START = date(2024, 7, 1)
RULES = ("momentum", "mean_reversion", "equal_weight")


def _symbols(source: MarketDataProvider) -> list[str]:
    return [i.symbol for i in source.instruments()]


def _equal(symbols: list[str]) -> dict[str, float]:
    return {s: 1 / len(symbols) for s in symbols}


class ScalesByTheWholeSeries:
    """Buys what is furthest below its highest close, counting the highs still to come."""

    def __init__(self, source: MarketDataProvider) -> None:
        self._high = source.panel(_symbols(source))["close"].max()

    def decide(self, market: MarketDataProvider) -> Mapping[str, float]:
        close = market.panel(_symbols(market))["close"].iloc[-1]
        return _equal([str(s) for s in (close / self._high).nsmallest(3).index])


class TodaysIndex:
    """Trades the past with an index of today: the five stocks that trade the most by value now."""

    def __init__(self, source: MarketDataProvider) -> None:
        panel = source.panel(_symbols(source))
        value = (panel["close"] * panel["volume"]).iloc[-20:].mean()
        self._members = [str(s) for s in value.nlargest(5).index]

    def decide(self, market: MarketDataProvider) -> Mapping[str, float]:
        return _equal(self._members)


@pytest.mark.parametrize("canary", [ScalesByTheWholeSeries, TodaysIndex])
def test_a_canary_is_caught_with_the_day_and_the_symbol(
    source: SyntheticProvider, canary: type
) -> None:
    found = check_lookahead(source, canary, start=START, checks=3)

    assert found
    assert all(f.symbols and f.day <= f.scrambled_after for f in found)


class BuysSurvivors:
    """Always holds A, and holds B only if B will still be trading on the last day."""

    def __init__(self, source: MarketDataProvider) -> None:
        self._b_survives = bool(pd.notna(source.panel(["B"])["close"]["B"].iloc[-1]))

    def decide(self, market: MarketDataProvider) -> Mapping[str, float]:
        return {"A": 0.1, "B": 0.1} if self._b_survives else {"A": 0.1}


def test_leaving_out_a_stock_that_later_stops_trading_is_caught() -> None:
    # Noise keeps the gaps where they are, so only cutting the future off shows this one.
    provider = FrameProvider(frame({"A": [100.0] * 8, "B": [50.0] * 5 + [float("nan")] * 3}))

    first, *_ = check_lookahead(provider, BuysSurvivors, checks=3)

    assert (first.day, first.symbols) == (date(2024, 1, 1), ("B",))
    assert "panel" not in vars(provider)  # the source is put back as it was
    assert "last_session" not in vars(provider)


@pytest.mark.parametrize("ask", ["last_session", "meta"])
def test_knowing_when_the_data_ends_is_caught(ask: str) -> None:
    provider = FrameProvider(frame({"A": [100.0] * 8}))

    class SellsBeforeTheEnd:
        def __init__(self, _: MarketDataProvider) -> None:
            end = provider.last_session() if ask == "last_session" else provider.meta().as_of
            assert end is not None
            self._end = end

        def decide(self, market: MarketDataProvider) -> Mapping[str, float]:
            return {} if (self._end - market.last_session()).days < 3 else {"A": 0.1}

    assert check_lookahead(provider, SellsBeforeTheEnd, checks=3)


def _walk_with_a_delisting() -> FrameProvider:
    rng = np.random.default_rng(3)
    close = 100 * np.exp(rng.normal(0, 0.02, (260, 8)).cumsum(axis=0))
    close[150:, 2] = np.nan
    return FrameProvider(frame(close.round(2)))


@pytest.mark.parametrize("rule", RULES)
def test_every_built_in_strategy_passes(source: SyntheticProvider, rule: str) -> None:
    spec = BacktestSpec(strategy=rule, lookback=60, top_n=3, rebalance_days=21)

    for prices, start in ((source, START), (_walk_with_a_delisting(), None)):
        assert check_lookahead(prices, lambda _: RankedStrategy(spec), start=start) == []


def _curves_up_to(source: MarketDataProvider, spec: BacktestSpec, day: date) -> list:
    return [p for p in research.run_backtest(source, spec).equity if p.date <= day]


def _changed_by_the_future(source: MarketDataProvider, spec: BacktestSpec) -> bool:
    day = date(2025, 1, 31)
    real = _curves_up_to(source, spec, day)
    assert real
    return any(
        _curves_up_to(ScrambledFuture(source, day, seed), spec, day) != real for seed in (1, None)
    )


@pytest.mark.parametrize("rule", RULES)
def test_the_research_backtest_does_not_read_the_future(
    source: SyntheticProvider, rule: str
) -> None:
    """The engine behind the API, which has no ``Strategy`` to hand to ``check_lookahead``."""
    spec = BacktestSpec(strategy=rule, lookback=60, top_n=3)

    assert not _changed_by_the_future(source, spec)


def test_a_research_backtest_that_reads_ahead_is_caught(
    source: SyntheticProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    honest = research.rebalance_weights
    monkeypatch.setattr(
        research,
        "rebalance_weights",
        lambda spec, close, rows: honest(spec, close, np.minimum(rows + 30, len(close) - 1)),
    )

    assert _changed_by_the_future(source, BacktestSpec(lookback=60, top_n=3))
