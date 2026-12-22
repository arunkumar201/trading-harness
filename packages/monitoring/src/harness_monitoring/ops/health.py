"""Health checks.

Liveness asks "is the process answering?" and runs no checks: restarting can't repair a database
or a feed, so their failures must never cause a restart. Readiness runs the checks.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, JsonValue, computed_field

from ..clock import Clock, from_us, to_us
from ..db import Database
from .audit import AuditLog

logger = logging.getLogger(__name__)

HealthStatus = Literal["ok", "degraded", "down"]

_RANK: dict[HealthStatus, int] = {"ok": 0, "degraded": 1, "down": 2}


class CheckResult(BaseModel):
    """``detail`` and ``data`` are shown to clients, so keep paths, keys and error text out."""

    model_config = ConfigDict(frozen=True)

    status: HealthStatus
    detail: str = ""
    data: dict[str, JsonValue] = Field(default_factory=dict)


class CheckReport(CheckResult):
    name: str
    critical: bool
    duration_ms: float


class HealthReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: HealthStatus
    checked_at: datetime
    checks: tuple[CheckReport, ...]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def ready(self) -> bool:
        """False only when a critical check is down: answer 503 then."""
        return self.status != "down"


class LivenessReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: Literal["ok"] = "ok"
    started_at: datetime
    uptime_seconds: float


class HealthCheck(Protocol):
    @property
    def name(self) -> str: ...

    async def check(self) -> CheckResult:
        """Must not block the event loop: put blocking work in a thread."""
        ...


@dataclass(frozen=True, slots=True)
class _Entry:
    check: HealthCheck
    critical: bool
    timeout: float


class HealthRegistry:
    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._started_at = clock.now()
        self._entries: dict[str, _Entry] = {}
        self._running: dict[str, asyncio.Task[CheckResult]] = {}

    def add(self, check: HealthCheck, *, critical: bool = True, timeout: float = 2.0) -> None:
        """A check that isn't critical can only degrade the whole, never take it down."""
        if check.name in self._entries:
            raise ValueError(f"a check named {check.name} is already there")
        self._entries[check.name] = _Entry(check, critical, timeout)

    def liveness(self) -> LivenessReport:
        now = self._clock.now()
        return LivenessReport(
            started_at=self._started_at, uptime_seconds=(now - self._started_at).total_seconds()
        )

    async def readiness(self) -> HealthReport:
        checks = tuple(await asyncio.gather(*map(self._run, self._entries.values())))
        return HealthReport(
            status=max(map(_effect, checks), key=_RANK.__getitem__, default="ok"),
            checked_at=self._clock.now(),
            checks=checks,
        )

    async def _run(self, entry: _Entry) -> CheckReport:
        name = entry.check.name
        started = time.perf_counter()
        # A check that timed out keeps running and is joined, not started again. A blocked thread
        # can't be stopped, so a new one for each request would use them all up.
        task = self._running.get(name)
        if task is None or task.done():
            task = self._running[name] = asyncio.create_task(_guarded(entry.check))
        await asyncio.wait({task}, timeout=entry.timeout)
        if not task.done():
            result = CheckResult(status="down", detail=f"no answer within {entry.timeout:g} s")
        elif task.cancelled():
            result = CheckResult(status="down", detail="check failed")
        else:
            result = task.result()
        return CheckReport(
            name=name,
            critical=entry.critical,
            status=result.status,
            detail=result.detail,
            data=result.data,
            duration_ms=round((time.perf_counter() - started) * 1000, 3),
        )


async def _guarded(check: HealthCheck) -> CheckResult:
    try:
        return await check.check()
    except Exception as exc:
        logger.error("health check %s failed: %s", check.name, type(exc).__name__)
        return CheckResult(status="down", detail="check failed")


def _effect(report: CheckReport) -> HealthStatus:
    return "degraded" if report.status == "down" and not report.critical else report.status


class DatabaseCheck:
    """Reads, then makes a real write that changes nothing, so a full disk shows up too.

    Give it its own ``Database``, so that a stuck check never holds the lock the alerts need.
    """

    name = "database"

    def __init__(self, db: Database) -> None:
        self._db = db

    async def check(self) -> CheckResult:
        return await asyncio.to_thread(self._check)

    def _check(self) -> CheckResult:
        started = time.perf_counter()
        row = self._db.one("SELECT MAX(version) AS v FROM schema_version")
        try:
            with self._db.transaction():
                self._db.execute("UPDATE schema_version SET version=version")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode & 0xFF != sqlite3.SQLITE_BUSY:
                raise
            return CheckResult(status="degraded", detail="another writer holds the database")
        return CheckResult(
            status="ok",
            data={
                "schema_version": row["v"] if row else None,
                "round_trip_ms": round((time.perf_counter() - started) * 1000, 3),
            },
        )


class DeliveryBacklogCheck:
    """Shows a dispatcher that has stopped, and messages that it gave up on."""

    name = "deliveries"

    def __init__(
        self,
        db: Database,
        clock: Clock,
        *,
        degraded_after: timedelta = timedelta(minutes=1),
        down_after: timedelta = timedelta(minutes=5),
    ) -> None:
        self._db = db
        self._clock = clock
        self._degraded_after = degraded_after
        self._down_after = down_after

    async def check(self) -> CheckResult:
        return await asyncio.to_thread(self._check)

    def _check(self) -> CheckResult:
        now = self._clock.now()
        now_us = to_us(now)
        row = self._db.one(
            "SELECT (SELECT MIN(next_attempt_us) FROM deliveries"
            "  WHERE status='pending' AND next_attempt_us<=?) AS pending_us,"
            " (SELECT MIN(lease_until_us) FROM deliveries"
            "  WHERE status='sending' AND lease_until_us<=?) AS expired_us,"
            " (SELECT COUNT(*) FROM deliveries WHERE status='dead' AND updated_us>?) AS dead",
            (now_us, now_us, to_us(now - timedelta(hours=24))),
        )
        if row is None:
            raise LookupError("the backlog query returned nothing")
        waiting = [us for us in (row["pending_us"], row["expired_us"]) if us is not None]
        age = now - from_us(min(waiting)) if waiting else timedelta(0)
        dead = int(row["dead"])

        status: HealthStatus = "ok"
        problems = []
        if age >= self._degraded_after:
            status = "down" if age >= self._down_after else "degraded"
            problems.append("notifications are waiting too long")
        if dead:
            status = "down" if status == "down" else "degraded"
            problems.append("some notifications could not be delivered")
        return CheckResult(
            status=status,
            detail="; ".join(problems),
            data={"oldest_due_seconds": age.total_seconds(), "dead_last_24h": dead},
        )


class AuditChainCheck:
    """Checks the audit log's hash chain now and then, and answers from the last result.

    Reading the whole log grows with its size, so a request never waits for it after the first.
    """

    name = "audit_chain"

    def __init__(
        self, audit: AuditLog, clock: Clock, *, every: timedelta = timedelta(hours=1)
    ) -> None:
        self._audit = audit
        self._clock = clock
        self._every = every
        self._last: tuple[datetime, CheckResult] | None = None
        self._running: asyncio.Task[CheckResult] | None = None

    async def check(self) -> CheckResult:
        if self._last is None:
            return await self.verify()
        checked_at, result = self._last
        if self._clock.now() - checked_at >= self._every:
            self._start()
        return result

    async def verify(self) -> CheckResult:
        """Check the whole chain now. Callers at the same time share one pass."""
        return await asyncio.shield(self._start())

    def _start(self) -> asyncio.Task[CheckResult]:
        if self._running is None or self._running.done():
            self._running = asyncio.create_task(self._verify())
            self._running.add_done_callback(_note_failure)
        return self._running

    async def _verify(self) -> CheckResult:
        broken = await asyncio.to_thread(self._audit.first_broken_seq)
        checked_at = self._clock.now()
        result = CheckResult(
            status="ok" if broken is None else "down",
            detail="" if broken is None else "the audit log was changed outside the app",
            data={"checked_at": checked_at.isoformat(), "first_broken_seq": broken},
        )
        self._last = (checked_at, result)
        return result


def _note_failure(task: asyncio.Task[CheckResult]) -> None:
    if not task.cancelled() and (error := task.exception()) is not None:
        logger.error("could not verify the audit chain: %s", type(error).__name__)
