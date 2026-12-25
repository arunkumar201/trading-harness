"""Strategies that peek must be caught, and honest ones must not be."""

from calendar import monthrange
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import get_args

import numpy as np
import pandas as pd
import pytest
from harness import research
from harness.calendar import sample_calendar
from harness.market import Instrument, MarketDataProvider, SyntheticProvider, listings
from harness.research import BacktestSpec
from harness.strategy import BarView, PortfolioView, Signal
from harness.strategy.registry import StrategyEntry, StrategyRegistry
from harness.testing import FrameProvider, frame
from harness_backtest import Lookahead, RankedStrategy, check_lookahead, run_spec
from harness_backtest.canary import ScrambledFuture

START = date(2024, 7, 1)
# Every rule the app offers, so that a new one is checked without anyone thinking of it.
RULES = get_args(BacktestSpec.model_fields["strategy"].annotation)


def _symbols(source: MarketDataProvider) -> list[str]:
    return [i.symbol for i in source.instruments()]


def _equal(symbols: list[str]) -> dict[str, float]:
    return {s: 1 / len(symbols) for s in symbols}


def _signals(weights: Mapping[str, float]) -> list[Signal]:
    return [Signal(symbol, weight) for symbol, weight in weights.items()]


def _as_written(signals: Sequence[Signal], bars: BarView) -> dict[str, float]:
    return {s.symbol: s.strength for s in signals}


def test_two_stocks_that_rank_within_a_paisa_are_no_reason_to_blame_a_strategy() -> None:
    # As after a split: adjusted prices are no whole paise.
    days = range(12)
    prices = frame({"A": [100 + n / 10_000 for n in days], "B": [100 + n / 5_000 for n in days]})
    spec = BacktestSpec(lookback=2, top_n=1, rebalance_days=1)

    found = check_lookahead(FrameProvider(prices), lambda _: RankedStrategy(spec), checks=3)

    assert found == []


class NoLongerListed(SyntheticProvider):
    """As with real prices: a stock that stopped trading keeps its bars and leaves the list."""

    def instruments(self) -> list[Instrument]:
        return [i for i in super().instruments() if i.symbol != "ZELQORA"]


def test_a_stock_that_is_not_on_the_nse_list_is_no_reason_to_blame_a_strategy() -> None:
    source = NoLongerListed(seed=11, end=date(2025, 6, 30), years=1)
    on_the_bse = [i.symbol for i in listings(source) if i.exchange == "BSE"][:3]
    assert len(on_the_bse) == 3
    for symbols, also in ((on_the_bse, []), (["ZELQORA", "NIMBRASK"], ["ZELQORA"])):
        spec = BacktestSpec(symbols=symbols, lookback=20, top_n=1)
        assert (
            check_lookahead(source, lambda _, s=spec: RankedStrategy(s), checks=2, also=also) == []
        )


class NoRoom(RankedStrategy):
    """Runs once. Every later one finds no memory."""

    made = 0

    def __init__(self, spec: BacktestSpec) -> None:
        super().__init__(spec)
        NoRoom.made += 1
        if NoRoom.made > 1:
            raise MemoryError


def test_too_little_memory_for_the_check_is_no_reason_to_blame_a_strategy(
    source: SyntheticProvider,
) -> None:
    strategies = StrategyRegistry([StrategyEntry("momentum", 1, NoRoom)])
    report = run_spec(source, BacktestSpec(lookback=60), strategies=strategies)
    assert report.figures and report.figures["lookahead"] is None
    assert "Nobody checked" in report.warnings[0]


class ScalesByTheWholeSeries:
    """Buys what is furthest below its highest close, counting the highs still to come."""

    def __init__(self, source: MarketDataProvider) -> None:
        self._high = source.panel(_symbols(source))["close"].max()

    id = "canary"

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal]:
        close = bars.panel(_symbols(bars))["close"].iloc[-1]
        return _signals(_equal([str(s) for s in (close / self._high).nsmallest(3).index]))


class TodaysIndex:
    """Trades the past with an index of today: the five stocks that trade the most by value now."""

    def __init__(self, source: MarketDataProvider) -> None:
        panel = source.panel(_symbols(source))
        value = (panel["close"] * panel["volume"]).iloc[-20:].mean()
        self._members = [str(s) for s in value.nlargest(5).index]

    id = "canary"

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal]:
        return _signals(_equal(self._members))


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

    id = "canary"

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal]:
        return _signals({"A": 0.1, "B": 0.1} if self._b_survives else {"A": 0.1})


def test_leaving_out_a_stock_that_later_stops_trading_is_caught() -> None:
    # Noise keeps the gaps where they are, so only cutting the future off shows this one.
    provider = FrameProvider(frame({"A": [100.0] * 8, "B": [50.0] * 5 + [float("nan")] * 3}))

    first, *_ = check_lookahead(provider, BuysSurvivors, sizing=_as_written, checks=3)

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

        id = "canary"

        def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal]:
            return _signals({} if (self._end - bars.session).days < 3 else {"A": 0.1})

    assert check_lookahead(provider, SellsBeforeTheEnd, sizing=_as_written, checks=3)


def test_a_last_digit_difference_is_not_a_peek_but_a_small_one_is() -> None:
    """Sums over a longer table can round differently, so an honest weight may move by a hair."""
    provider = FrameProvider(frame({"A": [100.0] * 8}))

    def drifts_by(step: float) -> list[Lookahead]:
        built = 0

        class Drifts:
            def __init__(self, _: MarketDataProvider) -> None:
                nonlocal built
                self._weight = 0.1 * (1 + built * step)
                built += 1

            id = "canary"

            def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal]:
                return _signals({"A": self._weight})

        return check_lookahead(provider, Drifts, sizing=_as_written, checks=3)

    assert drifts_by(1e-15) == []
    assert drifts_by(1e-6)


def test_a_strategy_that_breaks_without_its_future_is_caught() -> None:
    provider = FrameProvider(frame({"A": [100.0 + i for i in range(40)]}))

    class ReadsAhead:
        def __init__(self, _: MarketDataProvider) -> None:
            self._close = provider.panel(["A"])["close"]["A"]

        id = "canary"

        def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal]:
            now = len(bars.panel(["A"])["close"]) - 1
            return _signals(
                {"A": 0.1} if self._close.iloc[now + 30] > self._close.iloc[now] else {}
            )

    first, *_ = check_lookahead(
        provider, ReadsAhead, sizing=_as_written, end=date(2024, 1, 10), checks=3, seeds=()
    )

    assert (first.day, first.symbols) == (date(2024, 1, 1), ("A",))
    assert first.error is not None
    assert "IndexError" in first.error
    assert "panel" not in vars(provider)


def test_a_strategy_that_breaks_on_the_real_prices_is_an_error() -> None:
    class Broken:
        def __init__(self, _: MarketDataProvider) -> None: ...

        id = "canary"

        def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal]:
            raise KeyError("no such stock")

    with pytest.raises(KeyError, match="no such stock"):
        check_lookahead(FrameProvider(frame({"A": [100.0] * 8})), Broken, sizing=_as_written)


def test_month_end_comes_from_the_calendar_not_from_later_prices(source: SyntheticProvider) -> None:
    """The two ways in the README. Both hold a stock on the last session of each month only."""
    stock = _symbols(source)[:1]

    class FromThePrices:
        def __init__(self, prices: MarketDataProvider) -> None:
            days = prices.panel(stock)["close"].index.to_series()
            self._ends = set(days.groupby(days.dt.to_period("M")).max().dt.date)

        id = "canary"

        def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal]:
            return _signals(_equal(stock) if bars.session in self._ends else {})

    class FromTheCalendar:
        def __init__(self, _: MarketDataProvider) -> None:
            self._calendar = sample_calendar()  # as the made-up prices do

        id = "canary"

        def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal]:
            day = bars.session
            month_end = day.replace(day=monthrange(day.year, day.month)[1])
            left = self._calendar.session_count(day + timedelta(days=1), month_end)
            return _signals(_equal(stock) if left == 0 else {})

    end = date(2024, 8, 16)
    assert check_lookahead(source, FromThePrices, start=START, end=end, checks=3)
    assert check_lookahead(source, FromTheCalendar, start=START, end=end, checks=3) == []


def test_the_list_of_built_in_strategies_is_not_empty() -> None:
    assert "momentum" in RULES and len(RULES) >= 3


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
