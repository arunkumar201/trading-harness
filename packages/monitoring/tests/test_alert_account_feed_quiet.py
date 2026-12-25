"""The account rule, the stale feed rule and quiet times."""

from __future__ import annotations

from datetime import date, time, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from alert_support import DAY, STOCK, Desk, event
from conftest import ist
from harness_monitoring.alerts.rules import AlertSpec
from harness_monitoring.calendar import CalendarError, SessionCalendar
from harness_monitoring.clock import ManualClock
from harness_monitoring.types import AccountDay

LOSS = {"kind": "daily_loss"}
STALE = {"kind": "stale_feed", "seconds": 60}
NEXT_DAY = date(2026, 12, 23)


@pytest.fixture
def desk(db_path: Path, calendar: SessionCalendar, clock: ManualClock) -> Desk:
    return Desk(db_path, calendar, clock)


def account(desk: Desk, loss: int | str, **fields: object) -> AccountDay:
    now = desk.clock.now()
    values: dict[str, object] = {"session": desk.calendar.local_date(now), "as_of": now, **fields}
    return AccountDay(loss=Decimal(loss), max_daily_loss=Decimal(30_000), **values)  # type: ignore[arg-type]


def lose(desk: Desk, loss: int | str, **fields: object) -> int:
    desk.clock.advance(timedelta(seconds=1))
    return len(desk.engine.on_account(account(desk, loss, **fields)))


# --- daily loss


def test_daily_loss_warns_once_a_session_at_80_percent(desk: Desk) -> None:
    desk.add(LOSS, repeat="every")
    assert [lose(desk, x) for x in (-500, "23999.99", 24_000, 29_000, 1_000, 25_000)] == [
        0,
        0,
        1,
        0,
        0,
        0,
    ]
    assert desk.saved()[0].title == (
        "Today's loss is ₹24,000.00, 80% of the ₹30,000.00 daily limit"
    )
    desk.restart()
    assert lose(desk, 26_000) == 0
    desk.clock.set(ist(NEXT_DAY, 10))
    assert lose(desk, 26_000) == 1


def test_a_one_time_loss_alert_is_done_after_it_fires(desk: Desk) -> None:
    rule_id = desk.add(LOSS)
    assert lose(desk, 24_000) == 1
    assert desk.store.require(rule_id).status == "done"


def test_a_loss_alert_set_again_waits_for_another_day(desk: Desk) -> None:
    rule_id = desk.add(LOSS)
    assert lose(desk, 24_000) == 1
    desk.store.resume(rule_id, "arun")
    desk.engine.refresh()
    assert lose(desk, 26_000) == 0, "the loss it told of already"
    desk.clock.set(ist(NEXT_DAY, 10))
    assert lose(desk, 26_000) == 1


def test_an_account_from_another_session_is_ignored(desk: Desk) -> None:
    desk.add(LOSS)
    assert lose(desk, 29_000, session=date(2026, 12, 21)) == 0


def test_a_sample_account_never_uses_up_a_real_alert(desk: Desk) -> None:
    desk.add(LOSS)
    assert lose(desk, 29_000, is_sample=True) == 1
    assert lose(desk, 29_000, is_sample=True) == 0
    assert lose(desk, 29_000) == 1


@pytest.mark.parametrize(("loss", "limit"), [("NaN", "100"), ("10", "0"), ("10", "Infinity")])
def test_broken_account_figures_are_refused(desk: Desk, loss: str, limit: str) -> None:
    desk.add(LOSS)
    now = desk.clock.now()
    with pytest.raises(ValueError, match="account"):
        desk.engine.on_account(AccountDay(DAY, Decimal(loss), Decimal(limit), now))


@pytest.mark.parametrize(
    "fields",
    [{"instrument_id": STOCK}, {"fire_if_already_true": False}],
    ids=["instrument", "waiting"],
)
def test_a_loss_rule_refuses_settings_it_cannot_honour(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AlertSpec.model_validate({"name": "loss", "trigger": LOSS, **fields})


# --- stale feed


def wait(desk: Desk, seconds: float) -> int:
    desk.clock.advance(timedelta(seconds=seconds))
    return len(desk.engine.tick())


def test_a_stopped_feed_is_reported_once_for_each_outage(desk: Desk) -> None:
    desk.add(STALE, repeat="every")
    desk.send(100)
    assert [wait(desk, s) for s in (60, 1, 600)] == [0, 1, 0]
    assert desk.saved()[0].title == "RELIANCE has had no price for over 60 s"
    desk.send(100)
    assert wait(desk, 61) == 1


@pytest.mark.parametrize("age", [0, 5])
def test_a_price_sent_before_the_alert_still_ends_the_outage(desk: Desk, age: int) -> None:
    desk.add(STALE, repeat="every")
    desk.send(100)
    assert wait(desk, 61) == 1
    sent = desk.clock.now() - timedelta(seconds=age)
    assert desk.engine.on_quote(desk.quote(100, sent)).gate == "accepted"
    assert [wait(desk, s) for s in (0, 60 - age, 1, 600)] == [0, 0, 1, 0]


def test_a_restart_does_not_repeat_a_stale_feed_alert(desk: Desk) -> None:
    desk.add(STALE, repeat="every")
    assert wait(desk, 61) == 1
    desk.restart()
    assert wait(desk, 61) == 0


def test_a_restart_gives_the_feed_time_before_calling_it_stale(desk: Desk) -> None:
    desk.add(STALE)
    desk.send(100)
    desk.clock.advance(timedelta(minutes=10))
    desk.restart()
    assert [wait(desk, s) for s in (60, 1)] == [0, 1]


def test_a_closed_market_is_not_a_stale_feed(desk: Desk) -> None:
    desk.clock.set(ist(DAY, 16))
    desk.add(STALE, repeat="every")
    assert wait(desk, 3600) == 0
    desk.clock.set(ist(NEXT_DAY, 9, 16))
    assert wait(desk, 0) == 0, "the minute counts from the open"
    assert wait(desk, 1) == 1


def test_a_feed_still_stopped_the_next_day_is_reported_again(desk: Desk) -> None:
    desk.add(STALE, repeat="every")
    assert wait(desk, 61) == 1
    desk.clock.set(ist(NEXT_DAY, 10))
    assert wait(desk, 0) == 1


def test_a_sample_feed_does_not_make_the_real_one_stale(desk: Desk) -> None:
    desk.add(STALE, repeat="every")
    desk.send(100, is_sample=True)
    assert wait(desk, 61) == 1
    assert [f.is_sample for f in desk.saved()] == [True]


def test_an_outage_after_the_rule_was_made_is_new(desk: Desk) -> None:
    desk.add(STALE, fire_if_already_true=False)
    assert wait(desk, 61) == 1


def test_a_real_feed_is_still_watched_beside_sample_prices(desk: Desk) -> None:
    desk.add(STALE, repeat="every")
    desk.send(100)
    desk.send(100, is_sample=True)
    assert wait(desk, 61) == 2
    assert sorted(f.is_sample for f in desk.saved()) == [False, True]


def test_a_year_without_a_calendar_raises_no_stale_alert(db_path: Path, clock: ManualClock) -> None:
    class Gap(SessionCalendar):
        def session(self, day: date) -> None:
            raise CalendarError(str(day))

    desk = Desk(db_path, Gap(), clock)
    desk.add(STALE)
    assert wait(desk, 61) == 0


# --- quiet times

QUIET = {"start": "22:00", "end": "10:30"}


def channels(desk: Desk) -> list[str]:
    return sorted(r["channel"] for r in desk.db.all("SELECT channel FROM deliveries"))


@pytest.mark.parametrize(
    ("severity", "at", "expected"),
    [
        ("info", time(10, 0), ["in_app"]),
        ("warning", time(10, 29), ["in_app"]),
        ("info", time(10, 30), ["telegram"]),
        ("critical", time(10, 0), ["telegram"]),
    ],
)
def test_quiet_times_keep_outside_channels_silent(
    desk: Desk, severity: str, at: time, expected: list[str]
) -> None:
    desk.clock.set(ist(DAY, at.hour, at.minute))
    desk.add(
        {"kind": "price_level", "side": "above", "level": "100"},
        channels=["telegram"],
        severity=severity,
        quiet=QUIET,
    )
    assert len(desk.send(101, after=0)) == 1
    assert channels(desk) == expected


@pytest.mark.parametrize(("hour", "held"), [(23, True), (12, False)])
def test_quiet_times_run_over_midnight_and_cover_news(desk: Desk, hour: int, held: bool) -> None:
    desk.clock.set(ist(DAY, hour))
    desk.add({"kind": "event", "kinds": ["news"]}, channels=["telegram"], quiet=QUIET)
    assert len(desk.engine.on_event(event(desk.clock))) == 1
    assert channels(desk) == (["in_app"] if held else ["telegram"])


@pytest.mark.parametrize("quiet", [("09:00", "09:00"), ("09:00+05:30", "10:00")])
def test_unclear_quiet_times_are_refused(quiet: tuple[str, str]) -> None:
    spec = {"name": "q", "trigger": LOSS, "quiet": {"start": quiet[0], "end": quiet[1]}}
    with pytest.raises(ValidationError):
        AlertSpec.model_validate(spec)
