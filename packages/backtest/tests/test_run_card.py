"""A run can be done again from its card, and walk-forward periods keep their order."""

import json
from collections.abc import Sequence
from datetime import date
from decimal import Decimal

import numpy as np
import pytest
from harness.construction import VolatilityTarget
from harness.market import MarketDataProvider, SyntheticProvider
from harness.paper import PaperAccount
from harness.research import BacktestSpec
from harness.strategy import BarView, PortfolioView, Signal
from harness.testing import FrameProvider, SessionClock, frame
from harness_backtest import (
    BandRow,
    PriceBands,
    RankedStrategy,
    RunCard,
    rerun,
    run_backtest,
    run_card,
    walk_forward,
)

SPEC = BacktestSpec(strategy="momentum", lookback=60, top_n=5, rebalance_days=21)


def test_a_rerun_from_a_saved_card_gives_the_same_hash(source: SyntheticProvider) -> None:
    result = run_backtest(
        source,
        RankedStrategy(SPEC),
        sizing=VolatilityTarget(annual=0.2, lookback=40),
        start=date(2024, 7, 1),
        starting_cash=Decimal("750000.50"),
        bands=PriceBands([BandRow("ZELQORA", date(2020, 1, 1), Decimal("0.10"))], default=None),
        slippage_bps=7.5,
    )
    assert result.fills
    card = RunCard.from_json(run_card(result).to_json())

    again = rerun(card, SyntheticProvider(seed=11, end=date(2025, 6, 30), years=2))

    assert (again.same, again.changed) == (True, [])
    assert again.result.to_json() == result.to_json()
    assert card.started_at <= card.finished_at
    assert card.started_at.tzinfo is not None


def test_a_rerun_uses_the_days_of_the_first_run() -> None:
    prices = frame({"A": [100.0 + i for i in range(30)]})
    provider = FrameProvider(prices, visible=20)
    result = run_backtest(provider, RankedStrategy(BacktestSpec(strategy="equal_weight")))
    card = run_card(result)
    provider.advance(10)  # ten more sessions arrive

    again = rerun(card, provider)

    assert (again.same, again.changed) == (True, [])


def test_a_rerun_on_other_prices_says_what_changed() -> None:
    prices = {"A": [100.0, 101.0, 102.0, 103.0]}
    strategy = BacktestSpec(strategy="equal_weight")
    card = run_card(run_backtest(FrameProvider(frame(prices)), RankedStrategy(strategy)))
    prices["A"][2] = 90.0

    again = rerun(card, FrameProvider(frame(prices)))

    assert (again.same, again.changed) == (False, ["data"])


def test_a_card_holds_what_the_issue_lists() -> None:
    provider = FrameProvider(frame({"A": [100.0, 101.0, 102.0, 103.0]}))
    card = json.loads(run_card(run_backtest(provider, RankedStrategy(SPEC)), seed=9).to_json())

    assert card["spec"]["strategy"]["settings"]["lookback"] == 60
    assert (card["spec"]["start"], card["spec"]["end"]) == ("2024-01-01", "2024-01-04")
    assert set(card["versions"]) == {"data", "code", "limits", "charges"}
    assert all(card["versions"].values())
    assert card["seed"] == 9
    assert len(card["result_hash"]) == 64
    # A clone has a commit; a copy without git has None and still has versions.code.
    assert card["commit"] is None or len(card["commit"]) == 40


class Mine:
    id = "mine"

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal]:
        return [Signal("A")]


def a_tenth(signals: Sequence[Signal], bars: BarView) -> dict[str, float]:
    return {s.symbol: 0.1 for s in signals}


def test_a_strategy_the_card_cannot_make_is_passed_in() -> None:
    provider = FrameProvider(frame({"A": [100.0, 101.0, 102.0, 103.0]}))
    card = run_card(run_backtest(provider, Mine(), sizing=a_tenth))

    with pytest.raises(ValueError, match="pass the strategy mine"):
        rerun(card, provider)
    with pytest.raises(ValueError, match="pass the sizing rule a_tenth"):
        rerun(card, provider, strategy=Mine())
    with pytest.raises(ValueError, match="the run's strategy was"):
        rerun(card, provider, strategy=RankedStrategy(SPEC), sizing=a_tenth)
    assert rerun(card, provider, strategy=Mine(), sizing=a_tenth).same


def test_a_run_with_its_own_account_or_a_damaged_card_is_refused() -> None:
    provider = FrameProvider(frame({"A": [100.0, 101.0]}))

    def own(market: MarketDataProvider) -> PaperAccount:
        return PaperAccount(market, clock=SessionClock(market))

    card = run_card(run_backtest(provider, RankedStrategy(SPEC), account_factory=own))
    with pytest.raises(ValueError, match="an account of its own"):
        rerun(card, provider)
    for text in ("[]", '{"format": 2}', '{"format": 1, "spec": {}}'):
        with pytest.raises(ValueError, match="run card"):
            RunCard.from_json(text)


# --- walk-forward ---------------------------------------------------------------------------------


class Holds:
    def __init__(self, symbol: str) -> None:
        self.id = self._symbol = symbol
        self._done = False

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal] | None:
        if self._done:
            return None
        self._done = True
        return [Signal(self._symbol)]


CHOICES = {"a": lambda: Holds("A"), "b": lambda: Holds("B")}


def _turns(after: int) -> FrameProvider:
    """A rises until row ``after`` and falls from there. B does the opposite."""
    rng = np.random.default_rng(1)
    noise = rng.normal(0, 0.002, (80, 2))
    drift = np.where(np.arange(80) < after, 0.004, -0.004)
    returns = noise + np.column_stack([drift, -drift])
    closes = (100 * np.exp(returns.cumsum(axis=0))).round(2)
    return FrameProvider(frame({"A": closes[:, 0], "B": closes[:, 1]}))


def test_periods_are_in_order_and_the_choice_comes_from_before_the_test() -> None:
    walk = walk_forward(_turns(after=40), CHOICES, train=40, test=20)

    first, second = walk.periods
    assert first.train[1] < first.test[0] <= first.test[1] < second.test[0]
    assert second.train[1] < second.test[0]
    # A had risen before the first test and falls in it: the choice was made without knowing.
    assert first.chosen == "a"
    assert first.result.equity.iloc[-1] < 1_000_000
    state = walk.to_state()
    json.dumps(state, allow_nan=False)
    whole = np.prod([1 + p["test_return"] for p in state["periods"]]) - 1
    assert state["metrics"]["total_return"] == pytest.approx(whole, abs=1e-5)


def test_later_prices_do_not_change_an_earlier_choice() -> None:
    early = [walk_forward(_turns(after), CHOICES, train=40, test=20) for after in (40, 60)]

    assert early[0].periods[0].train_sharpe == early[1].periods[0].train_sharpe


def test_too_few_sessions_or_choices_is_an_error() -> None:
    with pytest.raises(ValueError, match="too few"):
        walk_forward(_turns(40), CHOICES, train=70, test=20)
    with pytest.raises(ValueError, match="nothing to choose"):
        walk_forward(_turns(40), {})


def test_the_first_period_learns_from_no_day_without_charge_rates() -> None:
    old = FrameProvider(frame({"A": [100.0] * 80, "B": [50.0] * 80}, start="2023-03-01"))
    walk = walk_forward(old, CHOICES, train=20, test=20)
    assert walk.periods[0].train[0] == date(2023, 4, 3)
    assert walk.to_state()["starts_late"] is True
    free = walk_forward(old, CHOICES, train=20, test=20, costs="zero")
    assert free.periods[0].train[0] == date(2023, 3, 1)
    assert free.to_state()["starts_late"] is False
