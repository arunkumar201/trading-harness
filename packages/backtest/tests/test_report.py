"""The report: figures worked out by hand, and a warning for each weak point."""

import json
import math
from collections.abc import Callable, Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import numpy as np
import pandas as pd
import pytest
from harness.domain import Coverage, IndexMembers, InstrumentId
from harness.market import DataMeta, SyntheticProvider
from harness.paper import PaperAccount, RiskLimits
from harness.research import BacktestSpec
from harness.strategy import BarView, PortfolioView, Signal
from harness.testing import FrameProvider, SessionClock, frame
from harness_backtest import (
    BandRow,
    IndexUniverse,
    Lookahead,
    PriceBands,
    RankedStrategy,
    RunResult,
    build_report,
    run_backtest,
)
from harness_backtest.metrics import before_costs, by_month, by_stock, measure

LOOSE = RiskLimits(
    max_position_pct=100,
    max_sector_pct=100,
    max_order_value=2_000_000,
    max_daily_loss=10_000_000,
    max_drawdown_pct=100,
)


class Scripted:
    id = "scripted"

    def __init__(self, *targets: Mapping[str, float] | None) -> None:
        self._targets = list(targets)

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal] | None:
        targets = self._targets.pop(0) if self._targets else None
        return None if targets is None else [Signal(s, w) for s, w in targets.items()]


def as_written(signals: Sequence[Signal], bars: BarView) -> dict[str, float]:
    return {s.symbol: s.strength for s in signals}


def run(
    prices: Mapping[str, Sequence[float]] | FrameProvider,
    *targets: Mapping[str, float] | None,
    **options: Any,
) -> RunResult:
    provider = prices if isinstance(prices, FrameProvider) else FrameProvider(frame(prices))
    return run_backtest(
        provider, Scripted(*targets), **{"sizing": as_written, "limits": LOOSE, **options}
    )


# --- figures --------------------------------------------------------------------------------------


def test_ten_days_worked_out_by_hand() -> None:
    # Returns of 0, 10, -10, 0, 10, -10, 10, 0, 0 and 10 percent on 100 rupees.
    days = pd.bdate_range("2024-01-01", periods=10)
    curve = [100, 110, 99, 99, 108.9, 98.01, 107.811, 107.811, 107.811, 118.5921]

    figures = measure(pd.Series(curve, index=days, dtype=float), 100.0)

    # Mean 0.2 / 10 = 0.02. Six squares of 0.01 less 10 x 0.02^2 leave 0.056; over 9 days that is a
    # variance of 0.0062222 and a deviation of 0.0788811.
    assert figures.not_defined == {}
    assert figures.values == pytest.approx(
        {
            "total_return": 0.185921,
            "annual_return": 1.185921**25.2 - 1,
            "volatility": 0.0788811 * math.sqrt(252),
            "sharpe": 0.02 / 0.0788811 * math.sqrt(252),
            "max_drawdown": 98.01 / 110 - 1,
            "drawdown_sessions": 7,  # from the third day to the ninth, below the 110 of the second
        },
        rel=1e-5,
    )


def test_a_loss_on_the_first_day_counts() -> None:
    figures = measure(pd.Series([90.0, 90.0], index=pd.bdate_range("2024-01-01", periods=2)), 100)

    assert (figures.values["max_drawdown"], figures.values["drawdown_sessions"]) == (-0.1, 2)


def test_returns_of_zero_are_not_defined_and_not_an_error() -> None:
    report = build_report(run({"A": [100.0] * 12}))

    json.dumps(report, allow_nan=False)
    assert report["metrics"]["total_return"] == 0
    assert report["metrics"]["volatility"] == 0
    for name in (
        "sharpe",
        "sortino",
        "calmar",
        "win_rate",
        "profit_factor",
        "cost_share",
    ):
        assert report["metrics"][name] is None
        assert report["not_defined"][name].endswith(".")
    assert report["sharpe_interval"] is None


def test_steady_growth_has_no_sharpe_ratio_instead_of_a_huge_one() -> None:
    # The same return every day, apart from the rounding of the numbers.
    days = pd.bdate_range("2024-01-01", periods=40)
    curve = pd.Series(100 * 1.001 ** np.arange(1, 41), index=days)

    figures = measure(curve, 100.0)

    assert figures.values["sharpe"] is None
    assert "no risk to divide by" in figures.not_defined["sharpe"]


def test_one_session_is_not_an_error() -> None:
    report = build_report(run({"A": [100.0]}))

    assert report["metrics"]["volatility"] is None
    assert "two sessions" in report["not_defined"]["volatility"]


def test_costs_turnover_and_exposure_worked_out_by_hand() -> None:
    result = run(
        {"A": [100.0, 100.0, 110.0, 120.0, 90.0]},
        {"A": 0.5},
        None,
        {},
        starting_cash=100_000,
        slippage_bps=10,
    )
    report = build_report(result)

    # 490 shares are bought at 100.10 and sold at 119.85, a tick below 119.88.
    assert [(f.quantity, f.price, f.slippage) for f in result.fills] == [
        (490, 100.1, 49.0),
        (490, 119.85, 73.5),
    ]
    charges = sum(f.charges for f in result.fills)
    figures = report["metrics"]
    assert figures["costs_inr"] == pytest.approx(charges + 122.5)
    # Before costs the 490 shares made 20 each.
    assert before_costs(result).iloc[-1] == pytest.approx(100_000 + 9_800)
    assert report["before_costs"]["total_return"] == pytest.approx(0.098)
    assert figures["total_return"] < 0.098
    assert figures["cost_share"] == pytest.approx((charges + 122.5) / 9_800, abs=1e-6)
    traded = 490 * (100.1 + 119.85) / 2
    assert figures["annual_turnover"] == pytest.approx(
        traded / result.equity.mean() / (5 / 252), rel=1e-6
    )
    invested = [0, 49_000 / result.equity.iloc[1], 53_900 / result.equity.iloc[2], 0, 0]
    assert figures["exposure"] == pytest.approx(sum(invested) / 5, abs=1e-6)
    assert (figures["trade_count"], figures["win_rate"], figures["profit_factor"]) == (1, 1, None)
    assert isinstance(figures["trade_count"], int)


def test_profit_by_stock_and_by_month_adds_up() -> None:
    prices = {"A": [100.0 + i for i in range(40)], "B": [80.0 - i for i in range(40)]}
    result = run(prices, {"A": 0.3, "B": 0.3})
    profit = result.equity.iloc[-1] - 1_000_000

    assert sum(by_stock(result).values()) == pytest.approx(profit)
    assert sum(by_month(result).values()) == pytest.approx(profit)
    assert by_stock(result)["A"] > 0 > by_stock(result)["B"]
    assert list(by_month(result)) == ["2024-01", "2024-02"]


def test_each_year_is_shown_by_itself() -> None:
    days = pd.bdate_range("2023-12-01", "2025-01-31")
    flat = pd.DataFrame({"A": np.linspace(100, 160, len(days)).round(2)}, index=days)
    result = run(FrameProvider(flat), {"A": 0.5})
    periods = build_report(result)["periods"]

    assert [p["from"][:4] for p in periods] == ["2023", "2024", "2025"]
    assert sum(p["sessions"] for p in periods) == len(days)
    whole = math.prod(1 + p["total_return"] for p in periods)
    assert whole == pytest.approx(result.equity.iloc[-1] / 1_000_000, abs=1e-5)


# --- the benchmark --------------------------------------------------------------------------------


def test_the_benchmark_is_an_even_split_after_costs() -> None:
    result = run({"A": [100.0, 100.0, 110.0], "B": [50.0, 50.0, 50.0]}, {"A": 0.1}, slippage_bps=0)

    # It buys at the second close. Before April 2024 a purchase costs STT 0.1%, stamp duty 0.015%,
    # and exchange and SEBI fees of 0.00345% with 18% GST.
    cost = 0.001 + 0.00015 + (0.0000335 + 0.000001) * 1.18
    assert result.benchmark.tolist() == pytest.approx([0, -cost, 0.05])
    named = build_report(result)["benchmark"]
    assert named["total_return"] == pytest.approx((1 - cost) * 1.05 - 1, abs=1e-6)
    assert "Equal parts" in named["name"]


def test_the_benchmark_uses_the_strategys_own_stocks() -> None:
    provider = FrameProvider(frame({"A": [100.0] * 4, "B": [50.0, 50.0, 100.0, 200.0]}))
    spec = BacktestSpec(strategy="equal_weight", symbols=["A"])

    result = run_backtest(provider, RankedStrategy(spec), limits=LOOSE)

    assert result.benchmark.max() == 0


def test_the_benchmark_follows_the_index_and_keeps_what_it_cannot_sell() -> None:
    gone = float("nan")
    closes = frame({"A": [100.0] * 40, "B": [50.0] * 40, "C": [10.0] * 30 + [20.0] * 10})
    closes.loc[closes.index[15] :, "B"] = gone  # B stops trading while it is held
    entry = closes.index[10].date()

    def members(day: date) -> list[str]:
        return ["A", "C"] if day >= entry else ["A", "B"]

    result = run_backtest(
        FrameProvider(closes),
        RankedStrategy(BacktestSpec(strategy="equal_weight", rebalance_days=1)),
        limits=LOOSE,
        slippage_bps=0,
        universe=IndexUniverse("MADE UP", Index(members)),
    )

    # On day 22 only A's half can be moved: a quarter each for A and C, and half stays in B.
    assert result.benchmark.iloc[30] == pytest.approx(0.25, abs=0.001)


class Index:
    def __init__(
        self,
        members: Callable[[date], list[str]],
        coverage: Callable[[date], Coverage] = lambda _: Coverage.COMPLETE,
    ) -> None:
        self._members, self._coverage = members, coverage

    def index_members(self, index: str, on: date, known_at: Any) -> IndexMembers:
        return IndexMembers(
            index=index,
            on=on,
            known_at=known_at,
            members=tuple(InstrumentId.of(s) for s in self._members(on)),
            coverage=self._coverage(on),
            first_covered=None,
            sources=("test",),
        )


# --- each warning ---------------------------------------------------------------------------------

STEADY = {"A": [100.0] * 4, "B": [50.0] * 4}


class Unadjusted(FrameProvider):
    def meta(self) -> DataMeta:
        return super().meta().model_copy(update={"adjusted": False})


def _universe(coverage: Coverage, *members: str) -> IndexUniverse:
    return IndexUniverse("MADE UP", Index(lambda _: list(members), lambda _: coverage))


def _plain_account() -> RunResult:
    return run(
        STEADY,
        {"A": 0.1},
        account_factory=lambda market: PaperAccount(market, clock=SessionClock(market)),
    )


def _churn(sessions: int) -> RunResult:
    turns = [{"A": 0.1} if i % 2 == 0 else {} for i in range(sessions)]
    return run({"A": [100.0 + i % 3 for i in range(sessions)]}, *turns)


def _flat(sessions: int) -> RunResult:
    return run({"A": [100.0] * sessions}, None)


def _three(others: float) -> RunResult:
    prices = {"A": [100.0, 100.0, 110.0], **{n: [100.0, 100.0, others] for n in "BC"}}
    return run(prices, dict.fromkeys("ABC", 0.1))


SETS_OFF: dict[str, tuple[str, Callable[[], RunResult]]] = {
    "made-up prices": (
        "These prices are made up",
        lambda: run_backtest(
            SyntheticProvider(seed=11, end=date(2025, 6, 30), years=1), Scripted(None)
        ),
    ),
    "not adjusted": ("not adjusted for splits", lambda: run(Unadjusted(frame(STEADY)), None)),
    "adjusted today": ("every corporate action known today", lambda: run(STEADY, None)),
    "no index history": ("survivorship bias", lambda: run(STEADY, None)),
    "days with no list": (
        "no member list of MADE UP for 4 of 4",
        lambda: run(STEADY, None, universe=_universe(Coverage.NONE)),
    ),
    "part of a list": (
        "may be incomplete on 4 of 4",
        lambda: run(STEADY, None, universe=_universe(Coverage.PARTIAL, "A")),
    ),
    "members with no price": (
        "1 members of MADE UP have no prices",
        lambda: run(STEADY, None, universe=_universe(Coverage.COMPLETE, "A", "GONE")),
    ),
    "outside the index": (
        "chose 1 stocks on days they were not known members",
        lambda: run(STEADY, {"B": 0.1}, universe=_universe(Coverage.COMPLETE, "A")),
    ),
    "days before the table of rates": (
        "no charge rates before 2023-04-01, so trading starts on 2023-04-03",
        lambda: run(FrameProvider(frame(STEADY, start="2023-03-30")), {"A": 0.1}),
    ),
    "charges not confirmed": (
        "Not confirmed from an official source: the depository charge, how amounts are rounded",
        lambda: run(STEADY, {"A": 0.1}),
    ),
    "charges not dated": ("one fixed set of rates (zerodha)", _plain_account),
    "band assumed": ("no price band listed, so a 20% band", lambda: run(STEADY, {"A": 0.1})),
    "too many fills for paper": ("a person has to resume the strategy", lambda: _churn(40)),
    "few trades": ("Only 0 trades were closed", lambda: run(STEADY, {"A": 0.1})),
    "short": ("covers 4 sessions, less than a year", lambda: run(STEADY, None)),
    "refused": (
        "1 orders were not placed",
        lambda: run(STEADY, {"A": 0.5}, limits=LOOSE.model_copy(update={"max_position_pct": 20.0})),
    ),
    "stopped": (
        "A risk limit stopped trading on 2024-01-03",
        lambda: run(
            {"A": [100.0, 100.0, 95.0, 95.0]},
            {"A": 0.5},
            limits=LOOSE.model_copy(update={"max_daily_loss": 5_000.0}),
        ),
    ),
    "stuck at the end": (
        "A did not trade on the last day",
        lambda: run({**STEADY, "A": [100.0, 100.0, 100.0, float("nan")]}, {"A": 0.1}),
    ),
    "one stock": (
        "Half of the profit or more came from one stock, A",
        lambda: run({**STEADY, "A": [100.0, 100.0, 110.0, 110.0]}, {"A": 0.1, "B": 0.1}),
    ),
    "one month": (
        "Half of the profit or more came from one month, 2024-01",
        lambda: run({"A": [100.0, 100.0, 110.0] + [110.0] * 40}, {"A": 0.1}),
    ),
}


@pytest.mark.parametrize("name", SETS_OFF)
def test_each_warning_is_set_off(name: str) -> None:
    words, make = SETS_OFF[name]

    assert len([w for w in build_report(make())["warnings"] if words in w]) == 1


@pytest.mark.parametrize(
    ("words", "sets_off", "does_not"),
    [
        ("trades were closed, too few", lambda: _churn(88), lambda: _churn(89)),  # 29 and 30
        ("less than a year", lambda: _flat(251), lambda: _flat(252)),
        # A gains 10%. The two others gain 5% each, then 6% each.
        ("came from one stock", lambda: _three(105.0), lambda: _three(106.0)),
    ],
    ids=["trades", "year", "one stock"],
)
def test_a_warning_begins_at_its_limit(
    words: str, sets_off: Callable[[], RunResult], does_not: Callable[[], RunResult]
) -> None:
    assert [w for w in build_report(sets_off())["warnings"] if words in w]
    assert not [w for w in build_report(does_not())["warnings"] if words in w]


def test_a_long_broad_run_with_known_inputs_sets_off_none_of_them() -> None:
    names = [f"S{i}" for i in range(12)]
    # Every stock gains the same each month, so none and no month stands out.
    rows = 300
    wave = [100.0 * 1.0004**i * (1 + 0.004 * (i % 2)) for i in range(rows)]
    prices = {n: [round(p, 2) for p in wave] for n in names}
    turns: list[Mapping[str, float] | None] = []
    for i in range(rows):
        half = names[:6] if (i // 20) % 2 == 0 else names[6:]
        turns.append(dict.fromkeys(half, 0.1) if i % 20 == 0 else None)
    first = date(2024, 5, 1)
    provider = FrameProvider(frame(prices, start=first.isoformat()))
    bands = PriceBands([BandRow(n, date(2020, 1, 1), Decimal("0.20")) for n in names])

    result = run(
        provider,
        *turns,
        bands=bands,
        limits=LOOSE.model_copy(
            update={"max_auto_fills_per_strategy": 10_000, "max_open_positions": 12}
        ),
        universe=_universe(Coverage.COMPLETE, *names),
    )
    warnings = build_report(result, lookahead=[])["warnings"]

    assert result.equity.iloc[-1] > 1_000_000
    # Left are the two that no run can avoid today: how prices are adjusted, and the charges.
    assert [w.split()[0] for w in warnings] == ["Prices", "Not"], warnings


def test_the_lookahead_check_is_part_of_the_report() -> None:
    result = run(STEADY, {"A": 0.1})
    day = date(2024, 1, 2)
    found = Lookahead(day, day + timedelta(days=1), ("A", "B"))

    assert any("Nobody checked" in w for w in build_report(result)["warnings"])
    clean = build_report(result, lookahead=[])
    assert clean["lookahead"] == []
    assert not any("future" in w for w in clean["warnings"])
    caught = build_report(result, lookahead=[found])
    assert caught["lookahead"] == [
        {
            "day": "2024-01-02",
            "scrambled_after": "2024-01-03",
            "symbols": ["A", "B"],
            "error": None,
        }
    ]
    assert "reads the future" in caught["warnings"][0]


def test_no_text_promises_a_profit() -> None:
    text = json.dumps(build_report(run(STEADY, {"A": 0.1}))).lower()

    assert not [w for w in ("expected", "will earn", "guarantee", "forecast") if w in text]
