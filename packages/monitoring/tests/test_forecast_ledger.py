from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from conftest import HOLIDAY, ist
from harness_monitoring.calendar import SessionCalendar
from harness_monitoring.clock import IST, ManualClock
from harness_monitoring.db import Database
from harness_monitoring.forecasts.ledger import (
    ForecastConflictError,
    ForecastLedger,
    ForecastRejectedError,
    UnknownForecastError,
)
from harness_monitoring.forecasts.models import Decision, ForecastRecord
from harness_monitoring.ops.audit import AuditLog
from harness_monitoring.ops.metrics import Metrics

TUE = date(2026, 12, 22)
WED = date(2026, 12, 23)
THU = date(2026, 12, 24)
MON = date(2026, 12, 28)


def forecast(**changes: Any) -> ForecastRecord:
    fields: dict[str, Any] = {
        "forecast_id": "f1",
        "instrument_id": "NSE:RELIANCE",
        "model_version": "m1",
        "made_at": ist(TUE, 10),
        "data_as_of": ist(TUE, 9, 59),
        "base_day": TUE,
        "horizon_sessions": 1,
        "reference_price": "100",
        "direction": "bullish",
        "probability": 0.6,
        "decision": "accepted",
        "cost_bps": 0,
        "thesis": {"summary": "s"},
        "is_sample": False,
    }
    return ForecastRecord.model_validate(fields | changes)


def make_ledger(db: Database, calendar: SessionCalendar, clock: ManualClock) -> ForecastLedger:
    return ForecastLedger(db, calendar, clock, AuditLog(db, clock), Metrics())


@pytest.fixture
def ledger(db: Database, calendar: SessionCalendar, clock: ManualClock) -> ForecastLedger:
    return make_ledger(db, calendar, clock)


# --- the model


@pytest.mark.parametrize(
    "changes",
    [
        {"data_as_of": ist(TUE, 10, 1)},
        {"decision": "rejected"},
        {"rejection_reasons": ["thin volume"]},
        {"probability": 1.01},
        {"probability": float("nan")},
        {"expected_return": float("inf")},
        {"reference_price": "0"},
        {"reference_price": "NaN"},
        {"horizon_sessions": 0},
        {"cost_bps": -1},
        {"neutral_band": -0.1},
        {"made_at": datetime(2026, 12, 22, 10)},  # noqa: DTZ001
        {"surprise": 1},
        {"thesis": {"summary": "s", "conditions": [{"kind": "moon_phase"}]}},
        {
            "thesis": {
                "summary": "s",
                "conditions": [{"kind": "price_break", "side": "below", "level": "101"}],
            }
        },
    ],
)
def test_bad_forecasts_are_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        forecast(**changes)


@given(
    price=st.decimals("0.01", "99999", places=4),
    probability=st.floats(0, 1),
    minutes=st.integers(0, 300),
)
def test_payload_round_trips_and_ignores_notation(
    price: Decimal, probability: float, minutes: int
) -> None:
    made = ist(TUE, 10) + timedelta(minutes=minutes)
    one = forecast(reference_price=price, probability=probability, made_at=made)
    assert ForecastRecord.model_validate_json(one.canonical_payload()) == one
    same = forecast(
        reference_price=Decimal(str(price) + "00"),
        probability=probability,
        made_at=made.astimezone(IST),
    )
    assert same.canonical_payload() == one.canonical_payload()


# --- recording


def test_record_and_read_back(ledger: ForecastLedger, db: Database) -> None:
    saved = ledger.record(forecast(), "researcher")
    assert saved == ledger.get("f1")
    assert saved.forecast == forecast()
    assert (saved.target_day, saved.target_close) == (WED, ist(WED, 15, 30))
    assert not saved.late
    assert not saved.calendar_uncertain
    entry = db.one("SELECT * FROM audit_log")
    assert entry is not None
    assert (entry["actor"], entry["object_id"]) == ("researcher", "f1")
    assert json.loads(entry["detail"])["hash"] == saved.hash
    assert ledger.get("nope") is None
    with pytest.raises(UnknownForecastError):
        ledger.require("nope")


def test_target_skips_holiday_and_weekend(ledger: ForecastLedger, clock: ManualClock) -> None:
    clock.set(ist(THU, 16))
    made = {"made_at": ist(THU, 16), "data_as_of": ist(THU, 16), "base_day": THU}
    assert date(2026, 12, 25) == HOLIDAY
    assert ledger.record(forecast(**made), "a").target_day == MON
    clock.set(ist(date(2026, 12, 31), 16))
    made = {"made_at": clock.now(), "data_as_of": clock.now(), "base_day": date(2026, 12, 31)}
    saved = ledger.record(forecast(forecast_id="f2", horizon_sessions=2, **made), "a")
    assert saved.target_day == date(2027, 1, 4)


def test_refused_from_the_close_of_the_target_session(
    ledger: ForecastLedger, clock: ManualClock, db: Database
) -> None:
    clock.set(ist(WED, 15, 30))
    with pytest.raises(ForecastRejectedError, match="already known"):
        ledger.record(forecast(), "a")
    clock.set(ist(WED, 15, 30) - timedelta(microseconds=1))
    assert ledger.record(forecast(), "a").late
    assert db.all("SELECT 1 FROM audit_log") != []


def test_other_refusals(ledger: ForecastLedger, clock: ManualClock) -> None:
    ahead = clock.now() + timedelta(seconds=31)
    with pytest.raises(ForecastRejectedError, match="future"):
        ledger.record(forecast(made_at=ahead), "a")
    with pytest.raises(ForecastRejectedError, match="before the base session"):
        ledger.record(forecast(base_day=WED), "a")
    clock.set(ist(HOLIDAY, 12))
    with pytest.raises(ForecastRejectedError, match="not a trading session"):
        ledger.record(forecast(base_day=HOLIDAY, made_at=clock.now()), "a")
    assert ledger.list() == ()


def test_small_clock_skew_is_accepted(ledger: ForecastLedger, clock: ManualClock) -> None:
    saved = ledger.record(forecast(made_at=clock.now() + timedelta(seconds=30)), "a")
    assert not saved.late


def test_base_day_is_the_indian_day_not_the_utc_day(
    ledger: ForecastLedger, clock: ManualClock
) -> None:
    # 00:30 IST on Wednesday is still Tuesday in UTC. Wednesday's session hasn't opened.
    clock.set(datetime(2026, 12, 22, 19, 0, tzinfo=UTC))
    night = {"made_at": clock.now(), "data_as_of": clock.now()}
    with pytest.raises(ForecastRejectedError):
        ledger.record(forecast(base_day=WED, **night), "a")
    saved = ledger.record(forecast(base_day=TUE, **night), "a")
    assert not saved.late
    # Tuesday's one-session target is Wednesday, which is open again until its close.
    assert ledger.list(is_open=True) == (saved,)


def test_late_by_delay(ledger: ForecastLedger, clock: ManualClock) -> None:
    clock.advance(timedelta(minutes=5))
    assert not ledger.record(forecast(), "a").late
    clock.advance(timedelta(microseconds=1))
    assert ledger.record(forecast(forecast_id="f2"), "a").late


def test_late_when_the_move_has_started(ledger: ForecastLedger, clock: ManualClock) -> None:
    def on_wednesday(forecast_id: str, minute: int) -> bool:
        clock.set(ist(WED, 9, minute))
        return ledger.record(
            forecast(forecast_id=forecast_id, made_at=clock.now(), horizon_sessions=5), "a"
        ).late

    assert not on_wednesday("before-open", 14)
    assert on_wednesday("at-open", 15)
    assert on_wednesday("mid-move", 21)


def test_uncovered_year_is_stored_but_flagged(db: Database, clock: ManualClock) -> None:
    ledger = make_ledger(db, SessionCalendar(covered_years=[2026]), clock)
    assert not ledger.record(forecast(), "a").calendar_uncertain
    assert ledger.record(forecast(forecast_id="f2", horizon_sessions=30), "a").calendar_uncertain


# --- duplicates


def test_same_forecast_twice_is_one_row(
    ledger: ForecastLedger, clock: ManualClock, db: Database
) -> None:
    first = ledger.record(forecast(), "a")
    clock.set(ist(MON, 12))  # A retry after the close must not fail, or change anything.
    assert ledger.record(forecast(reference_price="100.00"), "a") == first
    assert len(db.all("SELECT 1 FROM forecasts")) == len(db.all("SELECT 1 FROM audit_log")) == 1


def test_same_id_with_other_content_is_a_conflict(ledger: ForecastLedger) -> None:
    first = ledger.record(forecast(), "a")
    with pytest.raises(ForecastConflictError):
        ledger.record(forecast(probability=0.7), "a")
    assert ledger.list() == (first,)


def test_two_connections_writing_at_once(
    db_path: Path, db: Database, calendar: SessionCalendar, clock: ManualClock
) -> None:
    other_db = Database(db_path)
    ledgers = [make_ledger(d, calendar, clock) for d in (db, other_db)]
    start = threading.Barrier(2)
    errors: list[Exception] = []

    def work(ledger: ForecastLedger) -> None:
        try:
            start.wait()
            for i in range(20):
                ledger.record(forecast(forecast_id=f"f{i}"), "a")
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=work, args=(one,)) for one in ledgers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert len(ledgers[0].list()) == 20
    assert ledgers[0].list() == ledgers[1].list()
    assert ledgers[1].first_broken_seq() is None
    assert AuditLog(db, clock).first_broken_seq() is None
    other_db.close()


def test_a_failed_audit_saves_nothing(
    db: Database, calendar: SessionCalendar, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    audit = AuditLog(db, clock)
    ledger = ForecastLedger(db, calendar, clock, audit, Metrics())

    def fail(*_: object) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(audit, "record", fail)
    with pytest.raises(RuntimeError):
        ledger.record(forecast(), "a")
    assert ledger.list() == ()


# --- tampering


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE forecasts SET late=0",
        "DELETE FROM forecasts",
        "DELETE FROM audit_log",
        "INSERT OR REPLACE INTO audit_log SELECT * FROM audit_log",
    ],
)
def test_database_refuses_changes(ledger: ForecastLedger, db: Database, sql: str) -> None:
    ledger.record(forecast(), "a")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.execute(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE forecasts SET payload=replace(payload,'0.6','0.9') WHERE seq=2",
        "UPDATE forecasts SET late=1 WHERE seq=2",
        "UPDATE forecasts SET recorded_us=recorded_us-1 WHERE seq=2",
        "UPDATE forecasts SET target_day='2027-01-01' WHERE seq=2",
        "UPDATE forecasts SET is_sample=1 WHERE seq=2",
    ],
)
def test_tampering_is_found(ledger: ForecastLedger, db: Database, sql: str) -> None:
    for i in range(3):
        ledger.record(forecast(forecast_id=f"f{i}"), "a")
    assert ledger.first_broken_seq() is None
    db.execute("DROP TRIGGER forecasts_no_update")
    assert db.execute(sql) == 1
    assert ledger.first_broken_seq() == 2


def test_removing_a_forecast_is_found(ledger: ForecastLedger, db: Database) -> None:
    for i in range(3):
        ledger.record(forecast(forecast_id=f"f{i}"), "a")
    db.execute("DROP TRIGGER forecasts_no_delete")
    db.execute("DELETE FROM forecasts WHERE seq=2")
    assert ledger.first_broken_seq() == 3


# --- listing


def test_list_filters_and_pages(ledger: ForecastLedger, clock: ManualClock) -> None:
    ledger.record(forecast(forecast_id="a"), "x")
    ledger.record(forecast(forecast_id="b", instrument_id="NSE:TCS", horizon_sessions=5), "x")
    ledger.record(
        forecast(forecast_id="c", decision="rejected", rejection_reasons=["r"], is_sample=True), "x"
    )
    ledger.record(forecast(forecast_id="d", model_version="m2"), "x")

    def ids(**filters: Any) -> str:
        return "".join(s.forecast.forecast_id for s in ledger.list(**filters))

    assert ids() == "dcba"
    assert ids(instrument_id="NSE:TCS") == "b"
    assert ids(decision=Decision.REJECTED) == "c"
    assert ids(model_version="m2") == "d"
    assert ids(is_sample=False) == "dba"
    assert ids(limit=2) == "dc"
    assert ids(before_seq=ledger.list(limit=2)[-1].seq) == "ba"
    clock.set(ist(WED, 15, 29))
    assert ids(is_open=True) == "dcba"
    clock.set(ist(WED, 15, 30))
    assert ids(is_open=True) == "b"
    assert ids(is_open=False) == "dca"


def test_survives_a_restart(db_path: Path, calendar: SessionCalendar, clock: ManualClock) -> None:
    first = Database(db_path)
    saved = make_ledger(first, calendar, clock).record(forecast(), "a")
    first.close()
    second = Database(db_path)
    ledger = make_ledger(second, calendar, clock)
    assert ledger.list() == (saved,)
    ledger.record(forecast(forecast_id="f2"), "a")
    assert ledger.first_broken_seq() is None
    second.close()
