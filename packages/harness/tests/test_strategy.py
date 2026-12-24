from datetime import timedelta

import pytest
from harness.research import BacktestSpec
from harness.strategy import BarView, LaterBar, Strategy
from harness.strategy.registry import StrategyEntry, StrategyRegistry
from harness.testing import FrameProvider, frame
from harness.tools import ToolError

PRICES = {"A": [100.0, 101.0, 102.0, 103.0]}


def test_asking_for_a_later_bar_is_an_error() -> None:
    bars = BarView(FrameProvider(frame(PRICES), visible=4), session=frame(PRICES).index[1].date())
    later = bars.session + timedelta(days=1)

    for ask in (
        lambda: bars.panel(["A"], end=later),
        lambda: bars.panel(["A"], start=later),
        lambda: bars.bars("A", end=later),
        lambda: bars.bars("A", start=later),
    ):
        with pytest.raises(LaterBar):
            ask()


def test_the_newest_bar_shown_is_the_session() -> None:
    bars = BarView(FrameProvider(frame(PRICES)), session=frame(PRICES).index[1].date())

    assert bars.panel(["A"])["close"]["A"].tolist() == [100.0, 101.0]
    assert [b.close for b in bars.bars("A")] == [100.0, 101.0]
    assert [b.close for b in bars.bars("A", end=bars.session)] == [100.0, 101.0]


def test_a_view_that_is_kept_does_not_show_later_bars() -> None:
    provider = FrameProvider(frame(PRICES), visible=2)
    bars = BarView(provider)
    provider.advance()

    assert bars.panel(["A"])["close"]["A"].tolist() == [100.0, 101.0]
    assert BarView(provider).panel(["A"])["close"]["A"].tolist() == [100.0, 101.0, 102.0]


def test_a_strategy_is_found_by_name_and_version() -> None:
    def make(spec: BacktestSpec) -> Strategy:
        raise NotImplementedError

    old, new = StrategyEntry("trend", 1, make), StrategyEntry("trend", 3, make)
    registry = StrategyRegistry([new, old])
    assert registry.get("trend") is new and registry.get("trend", 1) is old
    with pytest.raises(ToolError, match=r"no version 2 of trend\. The newest is 3"):
        registry.get("trend", 2)
    with pytest.raises(ToolError, match="no strategy named magic"):
        registry.get("magic")
    with pytest.raises(ValueError, match="already registered"):
        registry.register(StrategyEntry("trend", 1, make))
    with pytest.raises(ValueError, match="1 or more"):
        registry.register(StrategyEntry("trend", 0, make))
