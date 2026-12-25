"""The forecast change rule: the direction turns, or the chance moves by so many points."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from alert_support import DAY, STOCK, Desk
from harness_monitoring.calendar import SessionCalendar
from harness_monitoring.clock import ManualClock
from harness_monitoring.types import ForecastUpdate

CHANGE = {"kind": "forecast_change"}
NEXT_DAY = date(2026, 12, 23)


@pytest.fixture
def desk(db_path: Path, calendar: SessionCalendar, clock: ManualClock) -> Desk:
    return Desk(db_path, calendar, clock)


def say(desk: Desk, before: float, now: float, **fields: Any) -> int:
    """One new forecast beside the one before. The direction follows the chance, unless given."""
    values: dict[str, Any] = {
        "instrument_id": STOCK,
        "session": DAY,
        "horizon_sessions": 5,
        "rises": now >= 0.5,
        "previous_rises": before >= 0.5,
        "model_version": "m1",
        "previous_model_version": "m1",
        "made_at": desk.clock.now(),
        **fields,
    }
    return len(desk.engine.on_forecast(ForecastUpdate(probability=now, previous=before, **values)))


@pytest.mark.parametrize(
    ("before", "now", "points", "fires"),
    [
        (0.5, 0.6, 10, 1),
        (0.7, 0.6, 10, 1),
        (0.5, 0.599, 10, 0),
        (0.6, 0.6, 1, 0),
        (0.5, 0.53, 2.5, 1),
    ],
)
def test_it_fires_from_this_many_points_up_or_down(
    desk: Desk, before: float, now: float, points: float, fires: int
) -> None:
    desk.add(CHANGE | {"points": points})
    assert say(desk, before, now) == fires


def test_a_turn_of_direction_fires_however_little_the_chance_moves(desk: Desk) -> None:
    desk.add(CHANGE | {"points": 50})
    assert say(desk, 0.51, 0.49) == 1
    title = desk.saved()[-1].title
    assert title == "RELIANCE forecast turned down: chance of a gain 51.0% before, 49.0% now"


def test_one_flip_raises_one_alert_also_after_a_restart(desk: Desk) -> None:
    desk.add(CHANGE, repeat="every")
    assert [say(desk, 0.6, 0.4), say(desk, 0.6, 0.4)] == [1, 0]
    desk.restart()
    assert say(desk, 0.6, 0.4) == 0
    assert say(desk, 0.4, 0.6, session=NEXT_DAY) == 1, "the next session's flip is another one"


def test_a_changed_model_raises_nothing(desk: Desk) -> None:
    desk.add(CHANGE)
    assert say(desk, 0.8, 0.2, model_version="m2") == 0
    assert say(desk, 0.8, 0.2) == 1


def test_a_one_time_alert_ends_after_a_real_forecast_only(desk: Desk) -> None:
    rule_id = desk.add(CHANGE)
    assert say(desk, 0.5, 0.7, is_sample=True) == 1
    assert desk.store.require(rule_id).status == "active"
    assert say(desk, 0.5, 0.7) == 1
    assert desk.store.require(rule_id).status == "done"


def test_other_stocks_are_ignored(desk: Desk) -> None:
    desk.add(CHANGE)
    assert say(desk, 0.6, 0.4, instrument_id="NSE:TCS") == 0


def test_broken_chances_are_refused(desk: Desk) -> None:
    with pytest.raises(ValueError, match="from 0 to 1"):
        say(desk, 0.5, float("nan"))
