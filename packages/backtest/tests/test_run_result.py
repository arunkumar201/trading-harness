"""What a run hands back: the same bytes every time, books that add up, and nothing left out."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest
from harness import research
from harness.market import MarketDataProvider, ShareAction, SyntheticProvider
from harness.paper import RiskLimits
from harness.research import BacktestSpec
from harness.strategy import BarView, PortfolioView, Signal
from harness.testing import FrameProvider, frame
from harness_backtest import BandRow, PriceBands, RankedStrategy, RunResult, run_backtest

SPEC = BacktestSpec(strategy="momentum", lookback=60, top_n=5, rebalance_days=21)
LOOSE = RiskLimits(
    max_position_pct=100,
    max_sector_pct=100,
    max_order_value=2_000_000,
    max_daily_loss=10_000_000,
    max_drawdown_pct=100,
)


class Scripted:
    """Wants what the test wrote for each call. Size it with :func:`as_written`."""

    id = "scripted"

    def __init__(self, *targets: Mapping[str, float] | None) -> None:
        self._targets = list(targets)

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal] | None:
        targets = self._targets.pop(0) if self._targets else None
        return None if targets is None else [Signal(s, w) for s, w in targets.items()]


def as_written(signals: Sequence[Signal], bars: BarView) -> dict[str, float]:
    return {s.symbol: s.strength for s in signals}


def test_five_days_and_two_trades_worked_out_by_hand() -> None:
    provider = FrameProvider(frame({"A": [100.0, 100.0, 110.0, 120.0, 90.0]}))

    result = run_backtest(
        provider,
        Scripted({"A": 0.5}, None, {}),
        sizing=as_written,
        limits=LOOSE,
        starting_cash=100_000,
        slippage_bps=0,
    )

    # Half of 98,000 (2% is kept back) buys 490 shares at the next close, 100. That costs 49,000.
    # Charges: STT 49.00, exchange 1.64, SEBI 0.05, GST 18% of 1.69 = 0.30, stamp duty 7.35.
    # They are sold at the close after the second decision, 120. That brings in 58,800.
    # Charges: STT 58.80, exchange 1.97, SEBI 0.06, GST 18% of 2.03 = 0.37, depository 15.34.
    bought, sold = (entry.fill for entry in result.ledger)
    assert bought is not None
    assert sold is not None
    assert (bought.side, bought.quantity, bought.price) == ("BUY", 490, Decimal("100.00"))
    assert (sold.side, sold.quantity, sold.price) == ("SELL", 490, Decimal("120.00"))
    assert (bought.charges, sold.charges) == (Decimal("58.34"), Decimal("76.54"))
    assert result.equity.tolist() == [
        100_000.00,
        99_941.66,  # 100,000 - 58.34
        104_841.66,  # 490 shares gained 10 each
        109_665.12,  # 50,941.66 + 58,800 - 76.54
        109_665.12,  # nothing is held when the price falls to 90
    ]
    assert [o.status for o in result.orders] == ["COMPLETE", "COMPLETE"]


def _with_a_split_and_a_delisting() -> FrameProvider:
    rng = np.random.default_rng(5)
    close = 100 * np.exp(rng.normal(0, 0.02, (150, 8)).cumsum(axis=0))
    close[90:, 0] /= 3
    close[120:, 2] = np.nan
    prices = frame(close.round(2))
    split = ShareAction(symbol="S0", ex_date=prices.index[90].date(), ratio=3)
    return FrameProvider(prices, actions=[split])


def _equal_weight(provider: MarketDataProvider) -> RunResult:
    spec = BacktestSpec(strategy="equal_weight", rebalance_days=10)
    return run_backtest(provider, RankedStrategy(spec), limits=LOOSE)


def test_the_same_run_twice_gives_the_same_bytes(source: SyntheticProvider) -> None:
    def once(provider: MarketDataProvider) -> RunResult:
        return run_backtest(provider, RankedStrategy(SPEC), start=date(2024, 7, 1))

    first = once(source)
    # A second source, so that nothing kept by the first one can help.
    again = once(SyntheticProvider(seed=11, end=date(2025, 6, 30), years=2))

    assert first.fills
    assert first.to_json() == again.to_json()
    assert (
        _equal_weight(_with_a_split_and_a_delisting()).to_json()
        == _equal_weight(_with_a_split_and_a_delisting()).to_json()
    )


def test_equity_is_cash_plus_holdings_in_the_ledger_on_every_day() -> None:
    provider = _with_a_split_and_a_delisting()

    result = _equal_weight(provider)

    kinds = Counter(entry.kind for entry in result.ledger)
    assert kinds["SPLIT"] == 1
    assert kinds["FILL"] > 50
    cash, shares = Decimal(1_000_000), Counter[str]()
    entries = list(result.ledger)
    # A stock that stopped trading keeps its last price.
    closes = provider.close.ffill()
    for day, equity in result.equity.items():
        assert isinstance(day, pd.Timestamp)
        while entries and entries[0].session <= day.date():
            entry = entries.pop(0)
            assert sum(entry.postings.values()) == 0
            cash += entry.postings.get("cash", Decimal(0))
            if entry.fill is not None:
                sign = 1 if entry.fill.side == "BUY" else -1
                shares[entry.fill.symbol] += sign * entry.fill.quantity
            else:
                shares[str(entry.symbol)] += entry.shares
        held = sum((n * Decimal(str(closes.loc[day, s])) for s, n in shares.items()), Decimal(0))
        assert Decimal(str(equity)) == cash + held, day
    assert not entries


def test_a_refused_order_is_in_the_result_with_its_reason() -> None:
    provider = FrameProvider(frame({"A": [100.0] * 4, "B": [50.0] * 4}))
    limits = LOOSE.model_copy(update={"max_position_pct": 20.0})

    result = run_backtest(
        provider, Scripted({"A": 0.5, "B": 0.1}), sizing=as_written, limits=limits
    )

    refused, filled = result.orders
    assert (refused.symbol, refused.status, refused.reason_code) == (
        "A",
        "REJECTED",
        "MAX_POSITION",
    )
    assert refused.reason
    assert (filled.symbol, filled.status) == ("B", "COMPLETE")
    assert result.refusals == {"MAX_POSITION": 1}
    assert json.loads(result.to_json())["refusals"] == {"MAX_POSITION": 1}


def test_a_run_names_the_versions_of_what_went_into_it() -> None:
    prices = {"A": [100.0, 101.0, 102.0, 103.0], "B": [50.0] * 4}

    def run(
        prices: Mapping[str, list[float]], limits: RiskLimits = LOOSE, **options: object
    ) -> RunResult:
        provider = FrameProvider(frame(prices))
        return run_backtest(
            provider, Scripted({"A": 0.1}), sizing=as_written, limits=limits, **options
        )

    base = run(prices).versions
    end = date(2024, 1, 3)

    assert run(prices).versions == base
    assert base.charges.startswith("NSE-2024-10-01-")
    # B is never bought, but the strategy could read its price.
    assert run({**prices, "B": [50.0, 50.0, 50.05, 50.0]}).versions.data != base.data
    band = PriceBands([BandRow("B", date(2020, 1, 1), Decimal("0.05"))])
    assert run(prices, bands=band).versions.data != base.data
    looser = run(prices, LOOSE.model_copy(update={"max_open_positions": 11})).versions
    assert (looser.limits != base.limits, looser.data == base.data) == (True, True)
    # A price from after the last day tested is not an input.
    later = {**prices, "A": [100.0, 101.0, 102.0, 99.0]}
    assert run(prices, end=end).versions == run(later, end=end).versions


@pytest.mark.parametrize("seed", [1, 2])
def test_the_quick_array_version_differs_only_by_what_the_readme_lists(seed: int) -> None:
    rng = np.random.default_rng(seed)
    close = (100 * np.exp(rng.normal(0, 0.01, (60, 5)).cumsum(axis=0))).round(2)
    provider = FrameProvider(frame(close))
    spec = BacktestSpec(
        strategy="equal_weight", rebalance_days=252, costs="zero", slippage_bps=0
    )  # one purchase, then hold

    quick = research.run_backtest(provider, spec)
    full = run_backtest(provider, RankedStrategy(spec), limits=LOOSE, slippage_bps=0)

    assert full.equity.index[1].date() == quick.equity[0].date  # both buy at the second close
    cost = float(full.account.charges_paid)
    assert cost > 0
    whole_shares = close.max()  # less than one share of each stock stays in cash
    for point in quick.equity:
        assert point.net is not None
        invested = 0.98 * point.net + 0.02 * 1_000_000 - cost
        assert full.equity[pd.Timestamp(point.date)] == pytest.approx(
            invested, abs=5 * whole_shares
        )
