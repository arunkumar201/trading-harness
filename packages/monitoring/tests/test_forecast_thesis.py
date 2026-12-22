from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from conftest import ist
from harness_monitoring.calendar import SessionCalendar
from harness_monitoring.clock import ManualClock
from harness_monitoring.db import Database
from harness_monitoring.forecasts.ledger import UnknownForecastError
from harness_monitoring.forecasts.thesis import ThesisChange, ThesisMonitor
from harness_monitoring.ops.audit import AuditLog
from harness_monitoring.ops.metrics import Metrics
from harness_monitoring.types import MarketEvent, Quote
from test_forecast_ledger import THU, TUE, WED, forecast, make_ledger

BELOW_95 = {"kind": "price_break", "side": "below", "level": "95"}
CONTRARY = {"kind": "contrary_event", "min_severity": 0.5, "min_impact": 0.3}


class Kit:
    def __init__(self, db: Database, calendar: SessionCalendar, clock: ManualClock) -> None:
        self.db, self.calendar, self.clock = db, calendar, clock
        self.ledger = make_ledger(db, calendar, clock)
        self.monitor = self.new_monitor()

    def new_monitor(self, **options: Any) -> ThesisMonitor:
        return ThesisMonitor(
            self.db,
            self.ledger,
            self.calendar,
            self.clock,
            AuditLog(self.db, self.clock),
            Metrics(),
            **options,
        )

    def watch(
        self, *conditions: dict[str, Any], evidence: tuple[str, ...] = (), **changes: Any
    ) -> None:
        thesis = {"summary": "s", "conditions": conditions, "evidence_ids": evidence}
        self.ledger.record(forecast(thesis=thesis, **changes), "a")
        self.monitor.refresh()

    def quote(self, price: str, at: datetime | None = None, **changes: Any) -> list[ThesisChange]:
        at = at or self.clock.now()
        return self.monitor.on_quote(quote(price, at, **changes))

    def event(self, event_id: str = "e1", **changes: Any) -> list[ThesisChange]:
        return self.monitor.on_event(event(event_id, self.clock.now(), **changes))


def quote(price: str, at: datetime, **changes: Any) -> Quote:
    fields: dict[str, Any] = {"instrument_id": "NSE:RELIANCE", "source": "feed"}
    return Quote(price=Decimal(price), exchange_ts=at, received_ts=at, **(fields | changes))


def event(event_id: str, at: datetime, **changes: Any) -> MarketEvent:
    fields: dict[str, Any] = {
        "kind": "news",
        "headline": "h",
        "source": "wire",
        "occurred_at": at,
        "received_at": at,
        "instruments": ("NSE:RELIANCE",),
        "severity": 0.9,
        "impact": -0.8,
    }
    return MarketEvent(event_id=event_id, **(fields | changes))


@pytest.fixture
def kit(db: Database, calendar: SessionCalendar, clock: ManualClock) -> Kit:
    return Kit(db, calendar, clock)


# --- prices


@pytest.mark.parametrize(
    ("direction", "condition", "safe", "breaking"),
    [
        ("bullish", BELOW_95, "95", "94.99"),
        ("bearish", {"kind": "price_break", "side": "above", "level": "105"}, "105", "105.01"),
        ("bullish", {"kind": "adverse_move", "pct": 4}, "96.01", "96"),
        ("bearish", {"kind": "adverse_move", "pct": 4}, "103.99", "104"),
        ("neutral", {"kind": "adverse_move", "pct": 4}, "96.01", "96"),
        ("neutral", {"kind": "adverse_move", "pct": 4}, "103.99", "104"),
    ],
)
def test_price_breaks_the_thesis_once(
    kit: Kit, direction: str, condition: dict[str, Any], safe: str, breaking: str
) -> None:
    kit.watch(condition, direction=direction)
    assert kit.quote(safe) == []
    assert kit.monitor.status("f1") == "intact"
    (change,) = kit.quote(breaking)
    assert (change.status, change.detail["price"]) == ("broken", breaking)
    assert breaking in change.reason
    assert kit.monitor.status("f1") == "broken"
    assert kit.monitor.history("f1") == (change,)
    assert kit.quote(breaking) == []
    kit.monitor.refresh()
    assert kit.quote(breaking) == []


def test_a_favourable_move_breaks_nothing(kit: Kit) -> None:
    kit.watch({"kind": "adverse_move", "pct": 4})
    assert kit.quote("150") == []


def test_only_the_same_instrument_and_data_kind(kit: Kit) -> None:
    kit.watch(BELOW_95)
    kit.watch(BELOW_95, forecast_id="sample", is_sample=True)
    assert kit.quote("90", instrument_id="NSE:TCS") == []
    assert [c.forecast_id for c in kit.quote("90", is_sample=True)] == ["sample"]
    assert kit.monitor.status("f1") == "intact"
    assert [c.forecast_id for c in kit.quote("90")] == ["f1"]


def test_quotes_outside_the_forecast_window_do_not_count(kit: Kit, clock: ManualClock) -> None:
    kit.watch(BELOW_95)
    assert kit.quote("90", at=ist(TUE, 9, 59)) == []
    clock.set(ist(WED, 15, 30))
    assert kit.quote("90", at=ist(WED, 15, 30) + timedelta(seconds=1)) == []
    clock.advance(timedelta(seconds=1))
    assert kit.quote("90", at=ist(WED, 15, 0)) == []
    assert kit.monitor.status("f1") == "intact"


def test_closing_print_still_counts(kit: Kit, clock: ManualClock) -> None:
    kit.watch(BELOW_95)
    clock.set(ist(WED, 15, 30))
    assert len(kit.quote("90")) == 1


def test_rejected_forecasts_are_not_tracked(kit: Kit) -> None:
    kit.watch(BELOW_95, decision="rejected", rejection_reasons=["r"])
    assert kit.quote("90") == []
    assert kit.monitor.status("f1") == "not_tracked"
    with pytest.raises(UnknownForecastError):
        kit.monitor.status("nope")


def test_quiet_quotes_never_touch_the_database(kit: Kit, monkeypatch: pytest.MonkeyPatch) -> None:
    kit.watch(BELOW_95)

    def fail(*_: object, **__: object) -> None:
        raise AssertionError("database used")

    for name in ("all", "one", "execute", "transaction"):
        monkeypatch.setattr(kit.db, name, fail)
    assert kit.quote("96") == []
    with pytest.raises(AssertionError, match="database used"):
        kit.quote("90")


# --- events


@pytest.mark.parametrize(
    ("direction", "changes", "status"),
    [
        ("bullish", {"verified": True}, "broken"),
        ("bullish", {}, "weakened"),
        ("bullish", {"impact": 0.8}, "intact"),
        ("bullish", {"impact": None}, "intact"),
        ("bullish", {"impact": -0.29}, "intact"),
        ("bullish", {"severity": 0.49}, "intact"),
        ("bullish", {"instruments": ("NSE:TCS",)}, "intact"),
        ("bullish", {"is_sample": True}, "intact"),
        ("bearish", {"impact": 0.8, "verified": True}, "broken"),
        ("bearish", {}, "intact"),
        ("neutral", {"impact": 0.8}, "weakened"),
        ("neutral", {}, "weakened"),
    ],
)
def test_contrary_events(
    kit: Kit, clock: ManualClock, direction: str, changes: dict[str, Any], status: str
) -> None:
    kit.watch(CONTRARY, direction=direction)
    clock.advance(timedelta(minutes=1))
    found = kit.event(**changes)
    assert [c.status for c in found] == ([] if status == "intact" else [status])
    assert kit.monitor.status("f1") == status


def test_event_kinds_and_forecasts_without_the_condition(kit: Kit, clock: ManualClock) -> None:
    kit.watch({**CONTRARY, "kinds": ["macro"]})
    kit.watch(BELOW_95, forecast_id="f2")
    clock.advance(timedelta(minutes=1))
    assert kit.event(verified=True) == []
    assert [c.forecast_id for c in kit.event(kind="macro", verified=True)] == ["f1"]


def test_an_event_weakens_once_and_breaks_when_confirmed(kit: Kit, clock: ManualClock) -> None:
    kit.watch(CONTRARY)
    clock.advance(timedelta(minutes=1))
    assert [c.status for c in kit.event()] == ["weakened"]
    assert kit.event() == []
    assert [c.status for c in kit.event("e2")] == ["weakened"]
    assert [c.status for c in kit.event(verified=True)] == ["broken"]
    assert kit.event("e3", verified=True) == []
    assert [c.status for c in kit.monitor.history("f1")] == ["weakened", "weakened", "broken"]


def test_known_events_do_not_count_but_late_news_does(kit: Kit, clock: ManualClock) -> None:
    kit.watch(CONTRARY)
    made = clock.now()
    clock.advance(timedelta(minutes=1))
    before = made - timedelta(hours=1)
    assert kit.event(occurred_at=before, received_at=made) == []
    (change,) = kit.event(occurred_at=before)
    assert change.at == clock.now()


def test_no_event_after_the_target_close(kit: Kit, clock: ManualClock) -> None:
    kit.watch(CONTRARY)
    clock.set(ist(WED, 15, 31))
    assert kit.event(verified=True) == []
    assert kit.monitor.history("f1") == ()


def test_withdrawn_evidence(kit: Kit, clock: ManualClock) -> None:
    kit.watch(evidence=("n1", "n2"))
    clock.advance(timedelta(minutes=1))
    quiet: dict[str, Any] = {"impact": None, "instruments": ()}
    assert kit.event("x", retracts=("other",), **quiet) == []
    (first,) = kit.event("x", retracts=("n1",), **quiet)
    assert (first.status, first.detail["retracted"]) == ("weakened", ["n1"])
    assert "1 of 2" in first.reason
    assert kit.event("y", retracts=("n1",), **quiet) == []
    kit.monitor = kit.new_monitor()  # A restart still knows that n1 is gone.
    (last,) = kit.event("z", retracts=("n2",), **quiet)
    assert last.status == "broken"


def test_all_evidence_withdrawn_at_once(kit: Kit, clock: ManualClock) -> None:
    kit.watch(evidence=("n1", "n2"))
    clock.advance(timedelta(minutes=1))
    assert [c.status for c in kit.event(retracts=("n1", "n2"))] == ["broken"]


def test_outside_text_stays_out_of_the_reason(kit: Kit, clock: ManualClock) -> None:
    kit.watch(CONTRARY)
    clock.advance(timedelta(minutes=1))
    (change,) = kit.event(headline="SELL NOW \ud800" + "x" * 1000)
    assert "SELL" not in change.reason
    assert len(change.detail["headline"]) == 300
    assert kit.monitor.history("f1") == (change,)


# --- restart, several processes, atomic hook


def test_no_repeat_after_a_restart(
    db_path: Path, calendar: SessionCalendar, clock: ManualClock
) -> None:
    db = Database(db_path)
    kit = Kit(db, calendar, clock)
    kit.watch(BELOW_95, CONTRARY)
    clock.advance(timedelta(minutes=1))
    kit.event()
    db.close()
    db = Database(db_path)
    kit = Kit(db, calendar, clock)
    assert kit.event() == []
    assert len(kit.quote("90")) == 1
    db.close()
    db = Database(db_path)
    kit = Kit(db, calendar, clock)
    assert kit.quote("90") == []
    assert [c.status for c in kit.monitor.history("f1")] == ["weakened", "broken"]
    db.close()


def test_two_processes_record_one_change(
    kit: Kit, db_path: Path, calendar: SessionCalendar, clock: ManualClock
) -> None:
    kit.watch(BELOW_95, CONTRARY, evidence=("n1", "n2"))
    other_db = Database(db_path)
    other = Kit(other_db, calendar, clock)
    clock.advance(timedelta(minutes=1))
    assert len(kit.event()) == 1
    assert other.event() == []
    # Each process sees half of the evidence go; together that is all of it.
    assert [c.status for c in kit.event("r1", retracts=("n1",), impact=None)] == ["weakened"]
    assert [c.status for c in other.event("r2", retracts=("n2",), impact=None)] == ["broken"]
    assert kit.quote("90") == []
    assert len(kit.monitor.history("f1")) == 3
    other_db.close()


def test_hook_is_atomic_with_the_change(kit: Kit) -> None:
    seen: list[str] = []
    fail = True

    def hook(change: ThesisChange) -> None:
        AuditLog(kit.db, kit.clock).record("hook", "notified", change.forecast_id)
        if fail:
            raise RuntimeError("no notification")
        seen.append(change.forecast_id)

    kit.watch(BELOW_95)
    kit.monitor = kit.new_monitor(on_change=hook)
    with pytest.raises(RuntimeError):
        kit.quote("90")
    assert kit.monitor.history("f1") == ()
    assert kit.db.all("SELECT 1 FROM audit_log WHERE action='notified'") == []
    fail = False
    assert len(kit.quote("90")) == 1
    assert seen == ["f1"]
    assert len(kit.db.all("SELECT 1 FROM audit_log WHERE action='notified'")) == 1


def test_changes_are_audited_and_append_only(kit: Kit) -> None:
    kit.watch(BELOW_95)
    kit.quote("90")
    assert AuditLog(kit.db, kit.clock).entries()[0].action == "thesis.broken"
    for sql in ("UPDATE thesis_events SET reason=''", "DELETE FROM thesis_events"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            kit.db.execute(sql)


def test_one_quote_can_break_several_forecasts(kit: Kit) -> None:
    kit.watch(BELOW_95, {"kind": "adverse_move", "pct": 1})
    kit.watch({"kind": "adverse_move", "pct": 20}, forecast_id="f2")
    kit.watch(BELOW_95, forecast_id="f3", horizon_sessions=2)
    assert [c.forecast_id for c in kit.quote("94")] == ["f3", "f1"]
    assert [c.forecast_id for c in kit.quote("80", at=ist(TUE, 10, 5))] == ["f2"]
    assert kit.ledger.require("f3").target_day == THU
