import json
from datetime import date, datetime

from harness.domain import Coverage, IndexMembers, InstrumentId
from harness.research import BacktestSpec
from harness.testing import FrameProvider, frame
from harness_backtest import IndexUniverse, RankedStrategy, build_report, run_backtest

CLOSES = frame({"A": [100.0] * 6, "B": [50.0] * 6, "C": [10.0, 10.0, 10.0, 20.0, 20.0, 20.0]})
DAYS = [d.date() for d in CLOSES.index]
EACH_DAY = BacktestSpec(strategy="equal_weight", rebalance_days=1)


class Index:
    """A and B, and GONE that has no prices. C takes the place of B on the fourth day."""

    def __init__(self, coverage: dict[date, Coverage] | None = None) -> None:
        self.coverage = coverage or {}
        self.asked: list[tuple[date, datetime]] = []

    def index_members(self, index: str, on: date, known_at: datetime) -> IndexMembers:
        self.asked.append((on, known_at))
        names = ["A", "GONE", "C" if on >= DAYS[3] else "B"]
        coverage = self.coverage.get(on, Coverage.COMPLETE)
        members = [] if coverage is Coverage.NONE else [InstrumentId.of(n) for n in names]
        return IndexMembers(
            index=index,
            on=on,
            known_at=known_at,
            members=tuple(members),
            coverage=coverage,
            first_covered=DAYS[0],
            sources=("test",),
        )


def run(index: Index, strategy: object | None = None):
    chosen = strategy or RankedStrategy(EACH_DAY)
    return run_backtest(FrameProvider(CLOSES), chosen, universe=IndexUniverse("MADE UP", index))


def test_a_strategy_gets_the_members_of_each_day() -> None:
    index = Index()
    result = run(index)

    assert [set(result.decisions[d]) for d in DAYS] == [{"A", "B"}] * 3 + [{"A", "C"}] * 3
    assert "B" not in {p.symbol for p in result.account.positions}  # sold after it left
    # C doubled on its first day in the index, before anyone could have bought it as a member.
    assert result.benchmark.abs().max() < 0.002
    assert all((at.date(), at.hour, at.minute) == (on, 15, 30) for on, at in index.asked)

    report = build_report(result)
    json.dumps(report, allow_nan=False)
    assert report["index"] == {
        "name": "MADE UP",
        "first_covered": DAYS[0].isoformat(),
        "sources": ["test"],
        "sessions": {"complete": 6, "partial": 0, "none": 0},
    }
    text = " ".join(report["warnings"])
    assert "today's" not in text
    assert "1 members of MADE UP have no prices" in text and "NSE:GONE" in text


def test_days_without_a_list_use_the_fixed_one_and_say_so() -> None:
    result = run(Index({DAYS[0]: Coverage.NONE, DAYS[1]: Coverage.PARTIAL}))

    assert set(result.decisions[DAYS[0]]) == {"A", "B", "C"}
    assert set(result.decisions[DAYS[1]]) == {"A", "B"}
    text = " ".join(build_report(result)["warnings"])
    assert "no member list of MADE UP for 1 of 6 sessions" in text and "survivorship bias" in text
    assert "may be incomplete on 1 of 6 sessions" in text


def test_a_strategy_with_its_own_stocks_is_reported() -> None:
    result = run(Index(), RankedStrategy(EACH_DAY.model_copy(update={"symbols": ["A", "C"]})))
    text = " ".join(build_report(result)["warnings"])
    assert "chose 1 stocks on days they were not known members" in text


def test_without_an_index_the_report_warns_as_before() -> None:
    report = build_report(run_backtest(FrameProvider(CLOSES), RankedStrategy(EACH_DAY)))
    assert report["index"] is None
    assert "survivorship bias" in " ".join(report["warnings"])
