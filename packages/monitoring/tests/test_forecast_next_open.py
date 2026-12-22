"""Scoring a forecast the way the prediction engine defines it: buy at the next open."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from conftest import ist
from harness_monitoring.calendar import SessionCalendar
from harness_monitoring.clock import ManualClock
from harness_monitoring.db import Database
from harness_monitoring.forecasts.models import Decision, Direction, EntryBasis
from harness_monitoring.forecasts.scorecard import ScorecardService
from harness_monitoring.predictions import forecast_from_prediction
from test_forecast_ledger import MON, THU, WED
from test_forecast_outcomes import BASE, Kit, bar

DAY_BEFORE = date(2026, 12, 21)
CHANCES = {
    "target": {"move": 0.1, "probability": 0.7},
    "loss": {"move": 0.05, "probability": 0.4},
}


@pytest.fixture
def kit(db: Database, calendar: SessionCalendar, clock: ManualClock) -> Iterator[Kit]:
    yield Kit(db, calendar, clock)


def record(kit: Kit) -> None:
    kit.after_close(horizon_sessions=2, cost_bps=50, entry="next_open", **CHANCES)


def test_the_return_runs_from_the_next_open_to_the_target_close(kit: Kit) -> None:
    record(kit)
    kit.history.put(BASE, bar(WED, 104, 114.4, 99, 105), bar(THU, 105, 111, 104, 109.2))
    kit.clock.set(ist(THU, 16))
    kit.evaluator.run()
    m = kit.measured()
    assert m.entry_basis is EntryBasis.NEXT_OPEN
    assert (m.entry_price, m.exit_day) == (Decimal(104), THU)
    assert m.actual_return == pytest.approx(0.05)
    assert m.net_return == pytest.approx(0.045)
    assert m.target_touched is True, "114.4 is exactly 10 percent above 104"
    assert m.loss_touched is False, "99 is 4.8 percent below 104"


def test_chances_of_touching_a_level_are_scored(kit: Kit) -> None:
    record(kit)
    kit.history.put(BASE, bar(WED, 104, 115, 99, 105), bar(THU, 105, 111, 104, 109.2))
    kit.clock.set(ist(THU, 16))
    kit.evaluator.run()
    overall = ScorecardService(kit.db, kit.ledger).score().overall
    assert overall.target is not None and overall.loss is not None
    assert overall.target.brier_score == pytest.approx(0.09)  # (0.7 - 1)^2
    assert overall.loss.brier_score == pytest.approx(0.16)  # (0.4 - 0)^2


def test_a_stock_locked_at_its_upper_limit_can_not_be_bought(kit: Kit) -> None:
    record(kit)
    kit.history.put(BASE, bar(WED, 105, 105, 105, 105), bar(THU, 105, 111, 104, 110))
    kit.clock.set(ist(THU, 16))
    kit.evaluator.run()
    assert "nobody could buy" in kit.reason()


def test_a_stock_locked_at_its_lower_limit_is_sold_later(kit: Kit) -> None:
    record(kit)
    days = [BASE, bar(WED, 100, 101, 99, 100), bar(THU, 90, 90, 90, 90)]
    kit.history.put(*days)
    kit.clock.set(ist(THU, 16))
    assert kit.evaluator.run().scored == 0
    kit.history.put(*days, bar(MON, 85, 86, 79, 80))
    kit.clock.set(ist(MON, 15, 40))
    assert kit.evaluator.run().scored == 0, "Monday's bar has not settled"
    kit.clock.set(ist(MON, 16))
    kit.evaluator.run()
    m = kit.measured()
    assert m.exit_day == MON and m.actual_return == pytest.approx(-0.2)


def test_a_missing_target_bar_waits_before_it_counts_as_a_suspension(kit: Kit) -> None:
    record(kit)
    kit.history.put(BASE, bar(WED, 100, 101, 99, 100), bar(MON, 85, 86, 79, 80))
    kit.clock.set(ist(MON, 16))
    assert kit.evaluator.run().scored == 0
    kit.clock.set(ist(date(2027, 1, 1), 16))  # Five sessions after the target.
    kit.evaluator.run()
    assert kit.measured().exit_day == MON


def prediction(**changes: Any) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "forecast_id": "fc_1",
        "instrument_id": "NSE:RELIANCE",
        "as_of_session": str(DAY_BEFORE),
        "created_at": "2026-12-21T12:00:00Z",
        "is_backfill": False,
        "spec": {"horizon": 5, "target": 0.03, "loss": 0.03},
        "expected_return": 0.02,
        "prob_positive": 0.6,
        "prob_target": 0.4,
        "prob_loss": 0.3,
        "round_trip_cost": 0.0035,
        "reference_close": 1500.5,
        "median_turnover": 1e9,
        "daily_volatility": 0.01,
        "regime": "up_calm",
        "model_id": "m1",
        "model_status": "approved",
        "data_kind": "real",
        "data_fingerprint": "x",
    } | changes


def test_a_prediction_becomes_a_saved_forecast(kit: Kit, calendar: SessionCalendar) -> None:
    kit.clock.set(ist(DAY_BEFORE, 17, 31))
    ranked = forecast_from_prediction(prediction(), calendar, rejection_reason=None)
    stored = kit.ledger.record(ranked, "prediction")
    assert (stored.late, stored.target_day) == (False, date(2026, 12, 29))
    assert (ranked.entry, ranked.direction) == ("next_open", Direction.BULLISH)
    assert ranked.cost_bps == pytest.approx(35)
    dropped = forecast_from_prediction(
        prediction(forecast_id="fc_2", expected_return=-0.01, data_kind="sample"),
        calendar,
        rejection_reason="low_liquidity",
    )
    assert (dropped.decision, dropped.direction) == (Decision.REJECTED, Direction.BEARISH)
    assert dropped.is_sample


def test_a_backfilled_prediction_is_refused(calendar: SessionCalendar) -> None:
    with pytest.raises(ValueError, match="backfilled"):
        forecast_from_prediction(prediction(is_backfill=True), calendar, rejection_reason=None)
