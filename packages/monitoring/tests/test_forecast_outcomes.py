from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from conftest import ist
from harness_monitoring.calendar import SessionCalendar
from harness_monitoring.clock import ManualClock
from harness_monitoring.db import Database
from harness_monitoring.forecasts.ledger import ForecastLedger, UnknownForecastError
from harness_monitoring.forecasts.models import EntryBasis, Measurement
from harness_monitoring.forecasts.outcomes import EvaluationSummary, OutcomeEvaluator
from harness_monitoring.ops.metrics import Metrics
from harness_monitoring.types import DailyBar, DailyHistory
from test_forecast_ledger import MON, THU, TUE, WED, forecast, make_ledger


def bar(day: date, *prices: float) -> DailyBar:
    """Prices are open, high, low, close."""
    o, h, low, c = (Decimal(str(p)) for p in prices)
    return DailyBar(day, o, h, low, c)


class FakeHistory:
    def __init__(self) -> None:
        self.data: dict[str, DailyHistory] = {}
        self.broken: set[str] = set()
        self.calls: list[tuple[str, date, date]] = []
        self.ratio: Decimal | None = None

    def put(self, *bars: DailyBar, instrument: str = "NSE:RELIANCE", **flags: Any) -> None:
        options: dict[str, Any] = {"source": "test", "adjusted": True} | flags
        self.data[instrument] = DailyHistory(bars, **options)

    def share_ratio(self, instrument_id: str, after: date, through: date) -> Decimal | None:
        return self.ratio

    def daily(self, instrument_id: str, start: date, end: date) -> DailyHistory:
        self.calls.append((instrument_id, start, end))
        if instrument_id in self.broken:
            raise ConnectionError("https://vendor/?key=SECRET")
        found = self.data.get(instrument_id, DailyHistory((), "test", True))
        return replace(found, bars=tuple(b for b in found.bars if start <= b.day <= end))


class Kit:
    def __init__(self, db: Database, calendar: SessionCalendar, clock: ManualClock) -> None:
        self.db, self.clock = db, clock
        self.ledger: ForecastLedger = make_ledger(db, calendar, clock)
        self.history = FakeHistory()
        self.metrics = Metrics()
        self.evaluator = OutcomeEvaluator(
            db, self.ledger, calendar, self.history, clock, self.metrics
        )

    def after_close(self, **changes: Any) -> None:
        """Record a forecast made on Tuesday evening, from Tuesday's close."""
        self.clock.set(ist(TUE, 16))
        now = self.clock.now()
        self.ledger.record(forecast(**{"made_at": now, "data_as_of": now} | changes), "a")

    def measured(self, forecast_id: str = "f1") -> Measurement:
        outcome = self.evaluator.latest(forecast_id)
        assert outcome is not None
        assert outcome.measurement is not None
        return outcome.measurement

    def reason(self, forecast_id: str = "f1") -> str:
        outcome = self.evaluator.latest(forecast_id)
        assert outcome is not None
        assert outcome.status == "unresolved"
        assert outcome.reason is not None
        return outcome.reason


@pytest.fixture
def kit(db: Database, calendar: SessionCalendar, clock: ManualClock) -> Iterator[Kit]:
    yield Kit(db, calendar, clock)


BASE = bar(TUE, 99, 101, 98, 100)
# Entry 100; low 95, high 112, exit 110. The base day's own range must not count.
MOVE = (BASE, bar(WED, 101, 112, 95, 105), bar(THU, 105, 111, 104, 110))


@pytest.mark.parametrize(
    ("changes", "net", "hit", "event", "adverse", "favourable"),
    [
        ({}, 0.095, True, True, -0.05, 0.12),
        ({"direction": "bearish"}, -0.105, False, True, -0.12, 0.05),
        ({"direction": "neutral", "neutral_band": 0.1}, None, True, True, None, None),
        ({"direction": "neutral", "neutral_band": 0.09}, None, False, True, None, None),
        ({"threshold_return": 0.1}, 0.095, True, False, -0.05, 0.12),
        ({"threshold_return": 0.09}, 0.095, True, True, -0.05, 0.12),
    ],
)
def test_measurements_by_hand(
    kit: Kit,
    changes: dict[str, Any],
    net: float | None,
    hit: bool,
    event: bool,
    adverse: float | None,
    favourable: float | None,
) -> None:
    kit.after_close(horizon_sessions=2, cost_bps=50, **changes)
    kit.history.put(*MOVE)
    kit.clock.set(ist(THU, 16))
    assert kit.evaluator.run() == EvaluationSummary(1, 1, 0, (), ())
    got = kit.measured()
    assert (got.entry_price, got.exit_price) == (Decimal(100), Decimal(110))
    assert got.entry_basis is EntryBasis.BASE_CLOSE
    assert got.actual_return == pytest.approx(0.10)
    assert got.net_return == (None if net is None else pytest.approx(net))
    assert (got.hit, got.event_happened, got.missing_days) == (hit, event, 0)
    assert got.max_adverse == (None if adverse is None else pytest.approx(adverse))
    assert got.max_favourable == (None if favourable is None else pytest.approx(favourable))
    assert kit.history.calls == [("NSE:RELIANCE", TUE, THU)]


@pytest.mark.parametrize("direction", ["bullish", "bearish"])
def test_no_move_is_no_hit_and_excursions_keep_their_sign(kit: Kit, direction: str) -> None:
    kit.after_close(direction=direction)
    kit.history.put(BASE, bar(WED, 100, 100, 100, 100))
    kit.clock.set(ist(WED, 16))
    kit.evaluator.run()
    got = kit.measured()
    assert (got.hit, got.event_happened) == (False, False)
    assert (str(got.max_adverse), str(got.max_favourable)) == ("0.0", "0.0")


def test_waits_for_the_settle_delay(kit: Kit) -> None:
    kit.after_close()
    kit.history.put(*MOVE)
    kit.clock.set(ist(WED, 16) - timedelta(microseconds=1))
    assert kit.evaluator.run().due == 0
    assert kit.evaluator.re_evaluate("f1") is None
    assert kit.history.calls == []
    kit.clock.set(ist(WED, 16))
    assert kit.evaluator.run().scored == 1
    assert kit.evaluator.run().due == 0


def test_rejected_forecasts_are_scored_too(kit: Kit) -> None:
    kit.after_close(decision="rejected", rejection_reasons=["thin"])
    kit.history.put(*MOVE)
    kit.clock.set(ist(WED, 16))
    assert kit.evaluator.run().scored == 1


def test_one_failing_instrument_does_not_stop_the_rest(kit: Kit) -> None:
    kit.after_close(forecast_id="bad", instrument_id="NSE:BAD")
    kit.after_close(forecast_id="nan", instrument_id="NSE:NAN")
    kit.after_close(forecast_id="good")
    kit.history.broken.add("NSE:BAD")
    kit.history.put(BASE, bar(WED, 1, 1, 1, float("nan")), instrument="NSE:NAN")
    kit.history.put(*MOVE)
    kit.clock.set(ist(WED, 16))
    summary = kit.evaluator.run()
    assert (summary.due, summary.scored) == (3, 1)
    assert summary.failed == (("bad", "ConnectionError"),)  # The message may hold a key.
    assert [i for i, _ in summary.pending] == ["nan"]
    kit.clock.set(ist(date(2027, 3, 1), 16))
    # An outage never turns into a final result; bad data does.
    assert kit.evaluator.run().unresolved == 1
    assert kit.evaluator.latest("bad") is None
    kit.history.broken.clear()
    kit.history.put(*MOVE, instrument="NSE:BAD")
    assert kit.evaluator.run().scored == 1


@pytest.mark.parametrize("missing", [TUE, WED])
def test_missing_bar_waits_then_gives_up_then_late_data_resolves(kit: Kit, missing: date) -> None:
    kit.after_close()
    kit.history.put(*(b for b in MOVE if b.day != missing))
    kit.clock.set(ist(WED, 16))
    summary = kit.evaluator.run()
    assert len(summary.pending) == 1
    assert str(missing) in summary.pending[0][1]
    assert kit.evaluator.latest("f1") is None

    # Five sessions after Wednesday 23rd, past the holiday and the weekend: Thursday 31st.
    gives_up = ist(date(2026, 12, 31), 16)
    kit.clock.set(gives_up - timedelta(seconds=1))
    assert kit.evaluator.run().unresolved == 0
    kit.clock.set(gives_up)
    assert kit.evaluator.run().unresolved == 1
    assert str(missing) in kit.reason()
    assert kit.evaluator.run().due == 0
    retry = kit.evaluator.run(retry_unresolved=True)
    assert (retry.due, retry.unresolved, len(retry.pending)) == (1, 0, 1)

    kit.history.put(*MOVE)
    assert kit.evaluator.run(retry_unresolved=True).scored == 1
    assert [(o.revision, o.status) for o in kit.evaluator.revisions("f1")] == [
        (1, "unresolved"),
        (2, "scored"),
    ]
    assert kit.evaluator.run(retry_unresolved=True).due == 0


def test_holiday_in_the_window_is_not_a_missing_day(kit: Kit) -> None:
    kit.after_close(horizon_sessions=3)
    kit.history.put(BASE, bar(THU, 100, 101, 99, 100), bar(MON, 100, 103, 99, 102))
    kit.clock.set(ist(MON, 16))
    kit.evaluator.run()
    assert kit.measured().missing_days == 1  # Only Wednesday. Friday 25th was a holiday.


def test_sample_and_real_data_never_mix(kit: Kit) -> None:
    kit.after_close()
    kit.after_close(forecast_id="s", instrument_id="NSE:S", is_sample=True)
    kit.history.put(*MOVE, is_sample=True)
    kit.history.put(*MOVE, instrument="NSE:S")
    kit.clock.set(ist(WED, 16))
    summary = kit.evaluator.run()
    assert (summary.scored, len(summary.pending)) == (0, 2)
    assert "sample" in summary.pending[0][1]
    kit.history.put(*MOVE, instrument="NSE:S", is_sample=True)
    assert kit.evaluator.run().scored == 1
    assert kit.measured("s").is_sample


# --- splits and the entry price


def test_split_adjusted_history_gives_the_true_return(kit: Kit) -> None:
    # The stock split 1:2 on Wednesday. The forecast saw 1000; history now says 500.
    kit.after_close(reference_price="1000")
    kit.history.put(bar(TUE, 495, 505, 490, 500), bar(WED, 500, 560, 495, 550))
    kit.clock.set(ist(WED, 16))
    kit.evaluator.run()
    got = kit.measured()
    assert got.actual_return == pytest.approx(0.10)
    assert got.reference_gap == pytest.approx(1.0)


def test_unadjusted_split_is_not_scored(kit: Kit) -> None:
    kit.after_close(reference_price="1000")
    kit.history.put(bar(TUE, 990, 1010, 985, 1000), bar(WED, 500, 560, 495, 550), adjusted=False)
    kit.clock.set(ist(WED, 16))
    assert kit.evaluator.run().unresolved == 1
    assert "split" in kit.reason()


def test_unadjusted_reference_far_from_the_base_close_is_not_scored(kit: Kit) -> None:
    kit.after_close(reference_price="121")
    kit.after_close(forecast_id="near", reference_price="120")
    kit.history.put(*MOVE, adjusted=False)
    kit.clock.set(ist(WED, 16))
    kit.evaluator.run()
    assert "far from the base close" in kit.reason()
    assert kit.measured("near").actual_return == pytest.approx(0.05)


@pytest.mark.parametrize(
    ("reference", "adjusted", "entry", "basis"),
    [
        ("98", False, 98, EntryBasis.REFERENCE_PRICE),
        ("98", True, 98, EntryBasis.REFERENCE_PRICE_ASSUMED),
        ("97.9", False, 100, EntryBasis.BASE_CLOSE_FALLBACK),
        ("200", True, 100, EntryBasis.BASE_CLOSE_FALLBACK),
    ],
)
def test_entry_for_a_forecast_made_during_the_session(
    kit: Kit, reference: str, adjusted: bool, entry: int, basis: EntryBasis
) -> None:
    kit.ledger.record(forecast(reference_price=reference), "a")
    kit.history.put(*MOVE, adjusted=adjusted)
    kit.clock.set(ist(WED, 16))
    kit.evaluator.run()
    got = kit.measured()
    assert (got.entry_price, got.entry_basis) == (Decimal(entry), basis)
    assert got.actual_return == pytest.approx(105 / entry - 1)


# --- corrections


def test_re_evaluate_adds_a_revision_only_when_the_result_changed(kit: Kit) -> None:
    kit.after_close()
    kit.history.put(*MOVE)
    kit.clock.set(ist(WED, 16))
    kit.evaluator.run()

    # A dividend rescales every price; the return is the same.
    kit.history.put(bar(TUE, 49.5, 50.5, 49, 50), bar(WED, 50.5, 56, 47.5, 52.5))
    kit.evaluator.re_evaluate("f1")
    assert len(kit.evaluator.revisions("f1")) == 1

    kit.history.put(BASE, bar(WED, 101, 112, 94, 95))
    latest = kit.evaluator.re_evaluate("f1")
    assert latest is not None
    assert latest.revision == 2
    assert kit.measured().actual_return == pytest.approx(-0.05)

    kit.history.put(BASE)  # Data went missing: the score stays.
    kit.clock.set(ist(date(2027, 2, 1), 16))
    assert kit.evaluator.re_evaluate("f1") == latest
    with pytest.raises(UnknownForecastError):
        kit.evaluator.re_evaluate("nope")


def test_two_evaluators_and_a_restart_store_one_outcome(
    kit: Kit, db_path: Path, calendar: SessionCalendar
) -> None:
    kit.after_close()
    kit.history.put(*MOVE)
    kit.clock.set(ist(WED, 16))
    other_db = Database(db_path)
    other = Kit(other_db, calendar, kit.clock)
    other.history = kit.history

    class RunsTheOtherFirst(FakeHistory):
        def daily(self, instrument_id: str, start: date, end: date) -> DailyHistory:
            kit.evaluator.run()
            return kit.history.daily(instrument_id, start, end)

    slow = OutcomeEvaluator(
        other_db, other.ledger, calendar, RunsTheOtherFirst(), kit.clock, Metrics()
    )
    assert slow.run().scored == 0
    assert len(other.evaluator.revisions("f1")) == 1
    assert other.evaluator.latest("f1") == kit.evaluator.latest("f1")
    assert other.evaluator.run().due == 0
    other_db.close()


def test_target_day_that_became_a_holiday_is_unresolved(
    kit: Kit, db: Database, clock: ManualClock
) -> None:
    kit.after_close()
    changed = SessionCalendar(holidays=[WED], covered_years=[2026])
    ledger = make_ledger(db, changed, clock)
    evaluator = OutcomeEvaluator(db, ledger, changed, kit.history, clock, Metrics())
    clock.set(ist(WED, 23))
    assert evaluator.run().due == 0
    clock.set(ist(THU, 1))
    assert evaluator.run().unresolved == 1
    assert "no session" in kit.reason()


def test_outcomes_are_append_only(kit: Kit) -> None:
    kit.after_close()
    kit.history.put(*MOVE)
    kit.clock.set(ist(WED, 16))
    kit.evaluator.run()
    for sql in ("UPDATE forecast_outcomes SET status='scored'", "DELETE FROM forecast_outcomes"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            kit.db.execute(sql)
    assert b'monitoring_outcomes_total{status="scored"} 1.0' in kit.metrics.render()
