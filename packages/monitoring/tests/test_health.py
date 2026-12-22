from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from collections.abc import Awaitable, Callable
from datetime import timedelta
from pathlib import Path

import pytest

from harness_monitoring.clock import ManualClock
from harness_monitoring.db import Database
from harness_monitoring.notify.base import ChannelError
from harness_monitoring.ops.audit import AuditLog
from harness_monitoring.ops.health import (
    AuditChainCheck,
    CheckResult,
    DatabaseCheck,
    DeliveryBacklogCheck,
    HealthRegistry,
    HealthStatus,
)
from harness_monitoring.schema import MIGRATIONS
from test_notify_support import FakeChannel, enqueue, failing, make_dispatcher
from test_notify_support import no_network as no_network


class Check:
    def __init__(self, name: str, run: Callable[[], Awaitable[CheckResult]]) -> None:
        self.name = name
        self._run = run

    async def check(self) -> CheckResult:
        return await self._run()


def _fixed(name: str, status: HealthStatus) -> Check:
    async def run() -> CheckResult:
        return CheckResult(status=status)

    return Check(name, run)


@pytest.mark.parametrize(
    ("checks", "overall", "ready"),
    [
        ([], "ok", True),
        ([("ok", True), ("ok", False)], "ok", True),
        ([("degraded", False), ("ok", True)], "degraded", True),
        ([("down", False), ("ok", True)], "degraded", True),
        ([("down", True), ("degraded", True)], "down", False),
    ],
)
def test_overall_status(
    clock: ManualClock, checks: list[tuple[HealthStatus, bool]], overall: str, ready: bool
) -> None:
    registry = HealthRegistry(clock)
    for n, (status, critical) in enumerate(checks):
        registry.add(_fixed(str(n), status), critical=critical)
    report = asyncio.run(registry.readiness())
    assert (report.status, report.ready) == (overall, ready)
    shown = json.loads(report.model_dump_json())
    assert shown["ready"] is ready
    assert [c["status"] for c in shown["checks"]] == [status for status, _ in checks]


def test_an_exception_is_down_and_leaks_nothing(
    clock: ManualClock, caplog: pytest.LogCaptureFixture
) -> None:
    async def broken() -> CheckResult:
        raise RuntimeError("SECRET at /srv/private")

    registry = HealthRegistry(clock)
    registry.add(Check("feed", broken))
    report = asyncio.run(registry.readiness())
    assert (report.checks[0].status, report.checks[0].detail) == ("down", "check failed")
    assert "SECRET" not in report.model_dump_json() + caplog.text
    assert "RuntimeError" in caplog.text


def test_a_hanging_check_times_out_and_is_not_started_twice(clock: ManualClock) -> None:
    starts = 0

    async def scenario() -> None:
        release = asyncio.Event()

        async def hang() -> CheckResult:
            nonlocal starts
            starts += 1
            await release.wait()
            return CheckResult(status="ok")

        registry = HealthRegistry(clock)
        registry.add(Check("slow", hang), timeout=0.02)
        registry.add(_fixed("fast", "ok"))
        reports = await asyncio.gather(*(registry.readiness() for _ in range(3)))
        assert {r.checks[0].status for r in reports} == {"down"}
        assert reports[0].checks[1].status == "ok"
        assert starts == 1
        release.set()
        await asyncio.sleep(0.01)
        assert (await registry.readiness()).status == "ok"
        assert starts == 2

    asyncio.run(scenario())


def test_liveness_ignores_the_checks(clock: ManualClock) -> None:
    registry = HealthRegistry(clock)
    registry.add(_fixed("database", "down"))
    clock.advance(timedelta(seconds=90))
    live = registry.liveness()
    assert (live.status, live.uptime_seconds) == ("ok", 90)
    with pytest.raises(ValueError, match="already"):
        registry.add(_fixed("database", "ok"))


def test_database_check(db: Database, db_path: Path) -> None:
    result = asyncio.run(DatabaseCheck(db).check())
    assert result.status == "ok"
    assert result.data["schema_version"] == len(MIGRATIONS)

    impatient = Database(db_path, busy_timeout_ms=10)
    with db.transaction():
        busy = asyncio.run(DatabaseCheck(impatient).check())
    assert (busy.status, busy.detail) == ("degraded", "another writer holds the database")

    impatient._conn.execute("PRAGMA query_only=ON")
    with pytest.raises(sqlite3.OperationalError):
        asyncio.run(DatabaseCheck(impatient).check())
    impatient.close()


def test_a_closed_database_is_down(clock: ManualClock, tmp_path: Path) -> None:
    database = Database(tmp_path / "x.db")
    database.close()
    registry = HealthRegistry(clock)
    registry.add(DatabaseCheck(database))
    assert not asyncio.run(registry.readiness()).ready


def test_backlog_age(db: Database, clock: ManualClock) -> None:
    check = DeliveryBacklogCheck(db, clock)
    assert asyncio.run(check.check()).status == "ok"
    enqueue(db, clock)
    seen: list[str] = []
    for seconds in (59, 1, 240):
        clock.advance(timedelta(seconds=seconds))
        seen.append(asyncio.run(check.check()).status)
    assert seen == ["ok", "degraded", "down"]
    assert asyncio.run(check.check()).data["oldest_due_seconds"] == 300


def test_backlog_counts_expired_leases_but_not_running_sends(
    db: Database, clock: ManualClock
) -> None:
    enqueue(db, clock)
    make_dispatcher(db, clock, FakeChannel())._claim("fake", 1)
    check = DeliveryBacklogCheck(db, clock)
    clock.advance(timedelta(seconds=59))
    assert asyncio.run(check.check()).data["oldest_due_seconds"] == 0
    clock.advance(timedelta(seconds=61))
    assert asyncio.run(check.check()).status == "degraded"


def test_backlog_shows_dead_letters_for_a_day(db: Database, clock: ManualClock) -> None:
    enqueue(db, clock)
    channel = FakeChannel(behave=failing(ChannelError("bad key", retryable=False)))
    asyncio.run(make_dispatcher(db, clock, channel).run_once())
    check = DeliveryBacklogCheck(db, clock)
    result = asyncio.run(check.check())
    assert (result.status, result.data["dead_last_24h"]) == ("degraded", 1)
    clock.advance(timedelta(hours=24))
    assert asyncio.run(check.check()).status == "ok"


def test_audit_chain_is_cached_then_checked_again(
    db: Database, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    audit = AuditLog(db, clock)
    audit.record("me", "rule.created", "r1")
    calls: list[int] = []
    real = audit.first_broken_seq

    def counted() -> int | None:
        calls.append(threading.get_ident())
        return real()

    monkeypatch.setattr(audit, "first_broken_seq", counted)

    async def scenario() -> None:
        check = AuditChainCheck(audit, clock)
        assert (await check.check()).status == "ok"
        db.execute("DROP TRIGGER audit_log_no_update")
        db.execute("UPDATE audit_log SET actor='someone else'")
        assert (await check.check()).status == "ok"  # still the cached answer
        assert len(calls) == 1

        clock.advance(timedelta(hours=1))
        assert (await check.check()).status == "ok"  # starts a new pass without waiting for it
        results = await asyncio.gather(check.verify(), check.verify())
        assert {r.status for r in results} == {"down"}
        assert len(calls) == 2
        assert (await check.check()).data["first_broken_seq"] == 1

    asyncio.run(scenario())
    assert threading.get_ident() not in calls
