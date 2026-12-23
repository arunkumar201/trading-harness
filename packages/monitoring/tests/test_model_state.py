from __future__ import annotations

import random
import sqlite3
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from conftest import ist
from harness_monitoring.calendar import SessionCalendar
from harness_monitoring.clock import ManualClock
from harness_monitoring.forecasts.model_state import (
    ModelKey,
    ModelNotStoppedError,
    ModelState,
    UnknownModelError,
    judge,
)
from harness_monitoring.forecasts.scorecard import Pair, rank_correlation
from harness_monitoring.service import MonitoringService
from harness_monitoring.tools import MonitoringTools
from harness_monitoring.types import DailyBar
from test_forecast_ledger import TUE, forecast
from test_forecast_outcomes import FakeHistory, bar
from test_forecast_scorecard import pair

HEALTHY, WATCH, STOP = ModelState.HEALTHY, ModelState.WATCH, ModelState.STOP_USING
KEY = ModelKey("m1", 1)
STOCKS = ("NSE:A", "NSE:B", "NSE:C", "NSE:D")
type Rows = list[tuple[float, bool]]


# --- the rule, by hand


def days(rows: Rows, count: int, *, first: int = 0, **changes: Any) -> list[Pair]:
    """The same forecasts on ``count`` target days: (probability, whether the price rose)."""
    return [
        pair(up, probability=p, target=TUE + timedelta(days=first + n), **changes)
        for n in range(count)
        for p, up in rows
    ]


GOOD: Rows = [(0.8, True), (0.8, True), (0.2, False), (0.2, False)]
RANDOM: Rows = [(0.8, True), (0.8, False), (0.2, True), (0.2, False)]


def with_returns(pairs: list[Pair]) -> list[Pair]:
    """``pair`` gives every forecast the same return. Rank correlation needs real ones."""
    found = []
    for p in pairs:
        assert p.outcome is not None and p.outcome.measurement is not None
        result = p.outcome.measurement
        moved = result.model_copy(
            update={"actual_return": 0.01 if result.event_happened else -0.01}
        )
        found.append(Pair(p.stored, p.outcome.model_copy(update={"measurement": moved})))
    return found


def state(rows: Rows, count: int, horizon: int = 1) -> ModelState:
    return judge(with_returns(days(rows, count)), horizon).state


def test_the_three_states() -> None:
    assert state(GOOD, 20) is HEALTHY
    assert state(RANDOM, 20) is STOP
    assert state([(0.5, True), (0.5, False)] * 2, 20) is WATCH, "it says nothing, and claims so"


def test_the_numbers_behind_a_stop() -> None:
    found = judge(with_returns(days(RANDOM, 20)), 1)
    # Brier: half at 0.2 squared, half at 0.8 squared. Always saying 50% scores 0.25.
    assert found.measures["brier_score"] == pytest.approx(0.34)
    assert found.measures["brier_skill"] == pytest.approx(-0.36)
    assert found.measures["rank_correlation"] == pytest.approx(0)
    assert found.measures["calibration_error"] == pytest.approx(0.3)
    assert (found.measures["n"], found.measures["n_target_days"]) == (80, 20)
    assert "50%" in found.reason


def test_too_few_results_never_stop_a_model() -> None:
    assert state(RANDOM, 9) is WATCH, "36 forecasts, but only 9 days"
    assert state(RANDOM, 10) is STOP
    assert state([(0.8, False), (0.2, True)], 14) is WATCH, "14 days, but only 28 forecasts"
    assert state(RANDOM, 49, horizon=5) is WATCH, "a 5-session horizon needs 50 days"
    assert state(RANDOM, 50, horizon=5) is STOP
    assert judge([], 1).state is WATCH


def test_one_very_bad_day_is_not_enough() -> None:
    crash = [(0.8, False)] * 40
    pairs = days(GOOD, 19) + days(crash, 1, first=19)
    found = judge(with_returns(pairs), 1)
    assert found.measures["brier_skill"] < 0
    assert found.state is WATCH


def test_only_the_newest_results_count() -> None:
    assert judge(with_returns(days(GOOD, 60) + days(RANDOM, 20, first=60)), 1).state is STOP
    assert judge(with_returns(days(RANDOM, 60) + days(GOOD, 20, first=60)), 1).state is HEALTHY


def test_late_and_unresolved_forecasts_do_not_count() -> None:
    good = with_returns(days(GOOD, 20))
    late = with_returns(days(RANDOM, 20, first=20, late=True))
    waiting = days(RANDOM, 20, first=20, unresolved=True)
    assert judge(good + late + waiting, 1) == judge(good, 1)


def test_rank_correlation() -> None:
    # Ranks 1 2 3 4 against 2 1 4 3: 1 - 6 * 4 / (4 * 15).
    assert rank_correlation([0.1, 0.2, 0.3, 0.4], [0.0, -0.5, 9.0, 0.1]) == pytest.approx(0.6)
    assert rank_correlation([0.5, 0.5], [0.1, 0.2]) is None
    assert rank_correlation([0.5], [0.1]) is None


# --- a made-up history with a known break


class Market:
    """Four stocks, one forecast each per session. A stock moves 1 percent a day.

    Until ``break_after`` sessions the chances are true: 80 percent means 8 rises in 10. After it
    the model says the same kind of thing, but the prices no longer listen.
    """

    def __init__(self, service: MonitoringService, history: FakeHistory) -> None:
        self.service, self.history = service, history
        self.random = random.Random(94)
        self.day = TUE
        self.bars: dict[str, list[DailyBar]] = {s: [bar(TUE, 100, 100, 100, 100)] for s in STOCKS}
        self.count = 0

    def run(self, sessions: int, *, broken: bool, **changes: Any) -> None:
        clock = self.service.clock
        assert isinstance(clock, ManualClock)
        for _ in range(sessions):
            clock.set(ist(self.day, 16))
            tomorrow = self.service.calendar.add_sessions(self.day, 1)
            for stock in STOCKS:
                chance = self.random.choice([0.2, 0.8])
                rises = self.random.random() < (0.5 if broken else chance)
                self._forecast(stock, chance, **changes)
                self._move(stock, tomorrow, rises)
            self.day = tomorrow
            clock.set(ist(self.day, 16, 5))
            self.service.score_forecasts()

    def _forecast(self, stock: str, chance: float, **changes: Any) -> None:
        self.count += 1
        now = self.service.clock.now()
        record = forecast(
            **{
                "forecast_id": f"f{self.count}",
                "instrument_id": stock,
                "probability": chance,
                "base_day": self.day,
                "made_at": now,
                "data_as_of": now,
                "reference_price": self.bars[stock][-1].close,
            }
            | changes
        )
        self.service.record_forecast(record, "prediction")

    def _move(self, stock: str, day: date, rises: bool) -> None:
        before = float(self.bars[stock][-1].close)
        after = round(before * (1.01 if rises else 0.99), 4)
        self.bars[stock].append(bar(day, before, max(before, after), min(before, after), after))
        self.history.put(*self.bars[stock], instrument=stock)


@pytest.fixture
def open_service(
    db_path: Path, calendar: SessionCalendar, clock: ManualClock
) -> Iterator[Callable[[FakeHistory], MonitoringService]]:
    opened = []

    def start(history: FakeHistory) -> MonitoringService:
        opened.append(MonitoringService(db_path, calendar, history, clock=clock))
        return opened[-1]

    yield start
    for service in opened:
        service.close()


@pytest.fixture
def market(open_service: Callable[[FakeHistory], MonitoringService]) -> Market:
    history = FakeHistory()
    return Market(open_service(history), history)


def now_state(service: MonitoringService, key: ModelKey = KEY) -> ModelState | None:
    found = service.models.get(key)
    return None if found is None else found.state


def warnings(service: MonitoringService) -> list[str]:
    service.clock.advance(timedelta(seconds=1))  # type: ignore[attr-defined]
    rows = service._api_db.all("SELECT title FROM notifications WHERE kind='model'")
    return [row["title"] for row in rows]


def test_a_model_that_turns_random_reaches_stop_using(market: Market) -> None:
    service = market.service
    market.run(1, broken=False)
    assert now_state(service) is WATCH, "one day proves nothing"
    market.run(29, broken=False)
    assert now_state(service) is HEALTHY
    assert service.models.may_use(KEY)
    assert warnings(service) == []

    market.run(20, broken=True)
    assert now_state(service) is STOP
    assert not service.models.may_use(KEY)
    assert warnings(service) == ["Stop using model m1 for 1 sessions"]
    entry = service.audit.entries(object_id="m1", limit=1)[0]
    assert (entry.actor, entry.action) == ("model-watch", "model.stop_using")
    assert service.audit.first_broken_seq() is None


def test_scoring_twice_changes_nothing(
    market: Market, open_service: Callable[[FakeHistory], MonitoringService]
) -> None:
    market.run(12, broken=True)
    service = market.service

    def rows() -> list[int]:
        return [
            service._api_db.all(f"SELECT COUNT(*) AS n FROM {table}")[0]["n"]  # noqa: S608
            for table in ("forecast_outcomes", "model_states", "notifications", "audit_log")
        ]

    before = rows()
    assert before[0] == 48, "one result for each forecast"
    service.score_forecasts()
    open_service(market.history).score_forecasts()  # As after a restart.
    assert rows() == before


def test_a_stop_lasts_until_a_person_undoes_it(market: Market) -> None:
    service = market.service
    market.run(20, broken=True)
    assert now_state(service) is STOP
    market.run(25, broken=False)
    assert now_state(service) is STOP, "good results alone don't bring a model back"

    with pytest.raises(ValueError, match="who"):
        service.models.allow_again(KEY, person=" ", reason="retrained")
    with pytest.raises(ValueError, match="who"):
        service.models.allow_again(KEY, person="model-watch", reason="retrained")
    change = service.models.allow_again(KEY, person="asha", reason="The feed was fixed.")
    assert (change.state, change.actor) == (WATCH, "asha")
    assert service.models.may_use(KEY)
    with pytest.raises(ModelNotStoppedError):
        service.models.allow_again(KEY, person="asha", reason="again")
    with pytest.raises(UnknownModelError):
        service.models.allow_again(ModelKey("m2", 1), person="asha", reason="x")


def test_after_an_undo_only_new_sessions_count(market: Market) -> None:
    service = market.service
    market.run(20, broken=True)
    service.models.allow_again(KEY, person="asha", reason="One more chance.")
    market.run(9, broken=True)
    assert now_state(service) is WATCH, "the old bad results are not held against it again"
    market.run(11, broken=True)
    assert now_state(service) is STOP
    assert len(warnings(service)) == 2
    assert [c.actor for c in service.models.history(KEY) if c.state is STOP] == ["model-watch"] * 2


def test_each_horizon_and_sample_data_have_their_own_state(market: Market) -> None:
    service = market.service
    market.run(20, broken=True)
    for stock in STOCKS:
        market.history.put(*market.bars[stock], instrument=stock, is_sample=True)
    market._forecast("NSE:A", 0.5, horizon_sessions=5)
    market._forecast("NSE:A", 0.5, is_sample=True)
    service._model_watch.refresh()
    assert {(c.key.horizon_sessions, c.key.is_sample): c.state for c in service.models.list()} == {
        (1, False): STOP,
        (5, False): WATCH,
        (1, True): WATCH,
    }


def test_the_tool_shows_the_states_and_can_not_undo_one(market: Market) -> None:
    market.run(20, broken=True)
    tools = MonitoringTools(market.service)
    output = tools.call("list_model_states", {}, actor="chat")
    assert output.summary == "1 model state. 1 must not be used."
    row = output.data["models"][0]
    assert (row["model_version"], row["state"], row["changed_by"]) == (
        "m1", "stop_using", "model-watch",
    )  # fmt: skip
    assert row["measures_then"]["brier_skill"] < 0
    assert [t.name for t in tools.all if "model" in t.name and t.changes_state] == []


def test_the_history_of_states_can_not_be_edited(market: Market) -> None:
    market.run(1, broken=False)
    for change in ("UPDATE model_states SET state='healthy'", "DELETE FROM model_states"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            market.service._api_db.execute(change)


def test_a_judging_that_failed_is_tried_again(
    market: Market, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = market.service
    market.run(9, broken=True)

    def fail() -> tuple[Any, ...]:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(service._model_watch, "refresh", fail)
    with pytest.raises(sqlite3.OperationalError):
        market.run(1, broken=True)
    monkeypatch.undo()
    before = service.models.get(KEY)
    assert before is not None and not before.measures["enough_data"]
    assert service.score_forecasts().scored == 0, "the results themselves were saved"
    after = service.models.get(KEY)
    assert after is not None and after.measures["n_target_days"] == 10
