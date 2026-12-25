"""Each strategy version is checked once for reading the future, and the report says so."""

from datetime import date
from typing import Any

import pytest
from harness.market import MarketDataProvider, SyntheticProvider
from harness.research import BacktestSpec
from harness.strategy import BarView, PortfolioView, Signal
from harness.strategy.registry import StrategyEntry, StrategyRegistry
from harness.testing import FrameProvider, frame
from harness.tools import ToolRegistry
from harness_backtest import check_version, replay_tool, run_spec, version_check
from harness_backtest.spec_run import STRATEGIES

UNCHECKED = "Nobody checked"
PEEKED = "reads the future"


class Peeking:
    """Buys the stocks that will have risen the most a week from now, from its own data source."""

    id = "peeking"

    def __init__(self, source: MarketDataProvider) -> None:
        self._source = source

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal]:
        symbols = [i.symbol for i in bars.instruments()]
        later = self._source.panel(symbols, start=bars.session)["close"].iloc[:6]
        return [Signal(str(s)) for s in (later.iloc[-1] / later.iloc[0]).nlargest(3).index]


@pytest.mark.parametrize("name", ["momentum", "mean_reversion", "equal_weight"])
def test_a_built_in_strategy_is_checked_and_passes(source: SyntheticProvider, name: Any) -> None:
    report = run_spec(source, BacktestSpec(strategy=name, lookback=60, start=date(2025, 4, 1)))
    assert report.figures and report.figures["lookahead"] == []
    assert not [w for w in report.warnings if UNCHECKED in w or PEEKED in w]


def test_a_strategy_that_peeks_is_flagged_first(source: SyntheticProvider) -> None:
    peeking = StrategyRegistry([StrategyEntry("momentum", 1, lambda _: Peeking(source))])
    report = run_spec(source, BacktestSpec(lookback=60, start=date(2025, 4, 1)), None, peeking)
    assert PEEKED in report.warnings[0]
    assert report.figures and report.figures["lookahead"][0]["symbols"]
    assert "panel" not in vars(source)  # the source is put back as it was


def test_a_version_is_checked_once(
    source: SyntheticProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []
    real = version_check.check_lookahead

    def counted(*arguments: Any, **options: Any) -> Any:
        calls.append(1)
        return real(*arguments, **options)

    monkeypatch.setattr(version_check, "check_lookahead", counted)
    entry = STRATEGIES.get("momentum")
    first = StrategyEntry("momentum", 7, entry.make)
    assert check_version(source, first) == check_version(source, first) == []
    assert len(calls) == 1
    check_version(source, StrategyEntry("momentum", 8, entry.make))
    assert len(calls) == 2


def test_too_few_prices_to_check_leave_the_warning() -> None:
    few = FrameProvider(frame({"A": [100.0] * 4, "B": [100.0] * 4}))
    assert check_version(few, STRATEGIES.get("momentum")) is None


async def test_the_replay_in_the_chat_is_checked_without_touching_the_shared_prices(
    source: SyntheticProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Other requests may read the same source while the check scrambles its copy.
    touched: list[str] = []
    monkeypatch.setattr(
        SyntheticProvider,
        "__setattr__",
        lambda self, name, value: (
            touched.append(name) if self is source else None,
            object.__setattr__(self, name, value),
        )[1],
    )

    class Connector:
        name = title = "replay"

        def tools(self) -> list[Any]:
            return [replay_tool(source)]

    asked = {"lookback": 60, "start": "2025-04-01"}
    result = await ToolRegistry([Connector()]).run("replay_backtest", asked)
    assert result.data["lookahead"] == []
    assert not [w for w in result.data["warnings"] if UNCHECKED in w]
    assert "panel" not in touched
