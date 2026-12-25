"""The forecast change rule, and news rules when a sample clock goes back at a restart."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from alert_support import DAY, STOCK, Desk, event
from harness_monitoring.alerts.rules import AlertSpec
from harness_monitoring.calendar import SessionCalendar
from harness_monitoring.clock import ManualClock
from harness_monitoring.types import ForecastUpdate

CHANGE = {"kind": "forecast_change"}
NEWS = {"kind": "event", "keywords": ["refinery"]}


@pytest.fixture
def desk(db_path: Path, calendar: SessionCalendar, clock: ManualClock) -> Desk:
    return Desk(db_path, calendar, clock)


def say(desk: Desk, before: float, now: float, **fields: object) -> int:
    values: dict[str, object] = {
        "instrument_id": STOCK,
        "session": DAY,
        "horizon_sessions": 5,
        "model_version": "m1",
        "received_at": desk.clock.now(),
        **fields,
    }
    return len(
        desk.engine.on_forecast(ForecastUpdate(probability=now, previous=before, **values))  # type: ignore[arg-type]
    )


@pytest.mark.parametrize(
    ("before", "now", "points", "fires"),
    [
        (0.5, 0.6, 10, 1),
        (0.6, 0.5, 10, 1),
        (0.5, 0.599, 10, 0),
        (0.5, 0.5, 1, 0),
        (0.5, 0.53, 2.5, 1),
    ],
)
def test_it_fires_from_this_many_points_up_or_down(
    desk: Desk, before: float, now: float, points: float, fires: int
) -> None:
    desk.add(CHANGE | {"points": points})
    assert say(desk, before, now) == fires


def test_one_forecast_raises_one_alert_also_after_a_restart(desk: Desk) -> None:
    desk.add(CHANGE, repeat="every")
    assert [say(desk, 0.5, 0.62), say(desk, 0.5, 0.62)] == [1, 0]
    desk.restart()
    assert say(desk, 0.5, 0.62) == 0
    assert say(desk, 0.5, 0.62, model_version="m2") == 0, "the same stock, horizon and session"
    assert say(desk, 0.62, 0.5, session=date(2026, 12, 23)) == 1
    title = desk.saved()[-1].title
    assert title == "RELIANCE forecast changed: chance of a rise 50.0% before, 62.0% now"


def test_a_one_time_alert_ends_after_a_real_forecast_only(desk: Desk) -> None:
    rule_id = desk.add(CHANGE)
    assert say(desk, 0.5, 0.7, is_sample=True) == 1
    assert desk.store.require(rule_id).status == "active"
    assert say(desk, 0.5, 0.7) == 1
    assert desk.store.require(rule_id).status == "done"


def test_other_stocks_horizons_and_older_forecasts_are_ignored(desk: Desk) -> None:
    desk.add(CHANGE | {"horizon_sessions": 5})
    assert say(desk, 0.5, 0.7, instrument_id="NSE:TCS") == 0
    assert say(desk, 0.5, 0.7, horizon_sessions=20) == 0
    assert say(desk, 0.5, 0.7, received_at=desk.clock.now() - timedelta(minutes=1)) == 0
    assert say(desk, 0.5, 0.7) == 1


def test_news_of_a_paused_time_is_old_when_the_alert_is_on_again(desk: Desk) -> None:
    rule_id = desk.add(CHANGE, repeat="every")
    desk.store.pause(rule_id, "arun")
    desk.engine.refresh()
    came = desk.clock.now()
    desk.clock.set(came + timedelta(minutes=1))
    desk.store.resume(rule_id, "arun")
    desk.engine.refresh()
    assert say(desk, 0.5, 0.7, received_at=came) == 0
    assert say(desk, 0.5, 0.7) == 1


def test_broken_chances_are_refused(desk: Desk) -> None:
    with pytest.raises(ValueError, match="from 0 to 1"):
        say(desk, 0.5, float("nan"))


def test_a_forecast_rule_needs_a_stock() -> None:
    with pytest.raises(ValidationError):
        AlertSpec.model_validate({"name": "x", "trigger": CHANGE})


def test_a_clock_that_goes_back_at_a_restart_holds_no_news_back(desk: Desk) -> None:
    """The sample clock starts again at ten, so what was saved can lie ahead of it."""
    desk.add(NEWS, repeat="every", cooldown_seconds=60)
    assert len(desk.engine.on_event(event(desk.clock))) == 1
    desk.clock.set(desk.clock.now() - timedelta(hours=1))
    desk.restart()
    assert len(desk.engine.on_event(event(desk.clock, "n2"))) == 1
    assert len(desk.engine.on_event(event(desk.clock, "n3"))) == 0, "the cooldown still holds"
