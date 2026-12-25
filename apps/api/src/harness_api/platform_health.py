"""How the platform itself is doing, for whoever runs it: jobs, events, backups, processes."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import Audit
from harness_api.cache import Cache
from harness_api.db import BackupRunRow, IntegrationStatusRow, JobRow, OutboxRow, Sessions
from harness_api.http import ApiError
from harness_api.tenancy import across
from harness_api.worker.queue import JobQueue, JobStatus, Record

Level = Literal["ok", "warning", "down", "not_configured"]

_BACKUP_EVERY = timedelta(hours=26)  # daily, with some room
_EVENTS_LATE = 30.0  # seconds, as the relay's own warning
_HEARD = timedelta(seconds=60)  # a process reports every 15 seconds
_FORGET = timedelta(days=1)


class Part(BaseModel):
    name: Literal["database", "redis", "events", "jobs", "backups"]
    level: Level
    detail: str


class ProcessView(BaseModel):
    process: str
    level: Level
    instances: int = Field(description="How many were heard from in the last minute")
    heard_at: datetime


class Overview(BaseModel):
    at: datetime
    parts: list[Part]
    processes: list[ProcessView] = Field(
        description="The ones that reported in the last day. `core` and `market` do not report yet"
    )


class JobView(BaseModel):
    """Without its payload, which can hold what a person asked for."""

    key: str
    kind: str
    status: JobStatus
    attempts: int
    max_attempts: int
    cancel_requested: bool
    error: str | None
    run_after: datetime
    created_at: datetime
    updated_at: datetime


class JobPage(BaseModel):
    jobs: list[JobView] = Field(description="Those that changed last come first")
    total: int = Field(description="How many fit the filters")
    counts: dict[JobStatus, int] = Field(description="Of all jobs, by status")
    kinds: list[str]


class EventView(BaseModel):
    """Without its payload: the audit log and the account show what happened."""

    seq: int
    event_id: str
    type: str
    created_at: datetime
    published_at: datetime | None


class EventPage(BaseModel):
    relay: Level
    detail: str
    waiting: int
    lag_seconds: float
    events: list[EventView] = Field(description="Newest first. Sent ones are kept for a week")


class BackupRun(BaseModel):
    stamp: str
    finished_at: datetime
    size_bytes: int


class BackupView(BaseModel):
    level: Level
    detail: str
    archiving: bool = Field(description="PostgreSQL copies its changes between two backups")
    last_archived_at: datetime | None
    last_failed_at: datetime | None
    failed_count: int
    runs: list[BackupRun] = Field(description="Newest first, at most 30")


class PlatformHealth:
    def __init__(self, sessions: Sessions, cache: Cache, audit: Audit) -> None:
        self._sessions = sessions
        self._cache = cache
        self._audit = audit
        self._queue = JobQueue(sessions)

    @asynccontextmanager
    async def _of_all(self, purpose: Literal["jobs", "outbox"]) -> AsyncIterator[AsyncSession]:
        """The rows of every customer. None of what they asked for leaves this file."""
        with across(purpose):
            async with self._sessions() as session:
                yield session

    async def overview(self) -> Overview:
        started = time.perf_counter()
        async with self._of_all("jobs") as session:
            await session.execute(text("SELECT 1"))
            milliseconds = (time.perf_counter() - started) * 1000
            counts = await _counts(session)
            heard = await session.execute(
                select(
                    IntegrationStatusRow.process,
                    IntegrationStatusRow.instance,
                    func.max(IntegrationStatusRow.checked_at),
                ).group_by(IntegrationStatusRow.process, IntegrationStatusRow.instance)
            )
            processes = _processes([(name, at) for name, _, at in heard])
        redis = await self._cache.state()
        events, backups = await self.events(limit=1), await self.backups()
        failed, waiting = counts[JobStatus.FAILED], counts[JobStatus.QUEUED]
        return Overview(
            at=datetime.now(UTC),
            parts=[
                Part(name="database", level="ok", detail=f"Answered in {milliseconds:.0f} ms."),
                Part(name="redis", level=redis, detail=_REDIS[redis]),
                Part(name="events", level=events.relay, detail=events.detail),
                Part(
                    name="jobs",
                    level="warning" if failed else "ok",
                    detail=f"{failed or 'No'} failed, {waiting} waiting, "
                    f"{counts[JobStatus.RUNNING]} running.",
                ),
                Part(name="backups", level=backups.level, detail=backups.detail),
            ],
            processes=processes,
        )

    # --- jobs -------------------------------------------------------------------------------

    async def jobs(
        self, status: JobStatus | None, kind: str | None, *, offset: int, limit: int
    ) -> JobPage:
        fits = []
        if status is not None:
            fits.append(JobRow.status == status)
        if kind is not None:
            fits.append(JobRow.kind == kind)
        async with self._of_all("jobs") as session:
            rows = await session.scalars(
                select(JobRow)
                .where(*fits)
                .order_by(JobRow.updated_at.desc(), JobRow.id)
                .offset(offset)
                .limit(limit)
            )
            total = await session.scalar(select(func.count()).select_from(JobRow).where(*fits))
            kinds = await session.scalars(select(JobRow.kind).distinct().order_by(JobRow.kind))
            return JobPage(
                jobs=[self._view(row) for row in rows],
                total=total or 0,
                counts=await _counts(session),
                kinds=list(kinds),
            )

    async def retry(self, key: str) -> JobView:
        """Queue a job again that failed or was cancelled."""
        if not await self._queue.restart(key, self._record("job.retry", key)):
            await self._job(key)  # 404 when there is none
            raise ApiError(409, "conflict", "Only a failed or cancelled job can run again.")
        return await self._job(key)

    async def cancel(self, key: str) -> JobView:
        before = await self._job(key)
        if before.status not in (JobStatus.QUEUED, JobStatus.RUNNING):
            raise ApiError(409, "conflict", "This job has already ended.")
        await self._queue.cancel(key, self._record("job.cancel", key))
        return await self._job(key)

    def _record(self, action: str, key: str) -> Record:
        async def write(session: AsyncSession) -> None:
            await self._audit.add(session, action, target=f"job:{key}")

        return write

    async def _job(self, key: str) -> JobView:
        async with self._of_all("jobs") as session:
            row = await session.get(JobRow, key)
        if row is None:
            raise ApiError(404, "not_found", "There is no job with that key.")
        return self._view(row)

    def _view(self, row: JobRow) -> JobView:
        return JobView(
            key=row.id,
            kind=row.kind,
            status=JobStatus(row.status),
            attempts=row.attempts,
            max_attempts=self._queue.max_attempts,
            cancel_requested=row.cancel_requested,
            error=row.error,
            run_after=row.run_after,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    # --- events -----------------------------------------------------------------------------

    async def events(self, *, only_waiting: bool = False, limit: int = 100) -> EventPage:
        unsent = OutboxRow.published_at.is_(None)
        async with self._of_all("outbox") as session:
            waiting, oldest = (
                await session.execute(
                    select(func.count(), func.min(OutboxRow.created_at)).where(unsent)
                )
            ).one()
            newest = select(OutboxRow).order_by(OutboxRow.seq.desc()).limit(limit)
            rows = await session.scalars(newest.where(unsent) if only_waiting else newest)
            events = [
                EventView(
                    seq=row.seq,
                    event_id=row.event_id,
                    type=row.type,
                    created_at=row.created_at,
                    published_at=row.published_at,
                )
                for row in rows
            ]
        lag = max(0.0, (datetime.now(UTC) - oldest).total_seconds()) if oldest else 0.0
        level: Level = "warning" if lag > _EVENTS_LATE else "ok"
        detail = f"{waiting} waiting." if waiting else "All events were sent."
        if (redis := await self._cache.state()) != "ok":
            level = redis
            detail = f"{_REDIS[redis]} {waiting} events wait in the database. None is lost."
        return EventPage(
            relay=level, detail=detail, waiting=waiting, lag_seconds=lag, events=events
        )

    # --- backups ----------------------------------------------------------------------------

    async def backups(self) -> BackupView:
        async with self._sessions() as session:
            runs = [
                BackupRun(stamp=r.stamp, finished_at=r.finished_at, size_bytes=r.size_bytes)
                for r in await session.scalars(
                    select(BackupRunRow).order_by(BackupRunRow.finished_at.desc()).limit(30)
                )
            ]
            archiving, archived_at, failed_at, failed = False, None, None, 0
            on_postgres = session.get_bind().dialect.name == "postgresql"
            if on_postgres:
                mode = await session.scalar(text("SELECT current_setting('archive_mode')"))
                archiving = mode in ("on", "always")
                archived_at, failed_at, failed = (
                    await session.execute(
                        text(
                            "SELECT last_archived_time, last_failed_time, failed_count"
                            " FROM pg_stat_archiver"
                        )
                    )
                ).one()
        level: Level = "ok"
        if not on_postgres:
            level, detail = "not_configured", "This app runs on SQLite, which has no backups here."
        elif not archiving:
            level, detail = "warning", "PostgreSQL does not archive its changes."
        elif failed_at and (archived_at is None or failed_at > archived_at):
            level, detail = "down", "PostgreSQL could not archive its last changes."
        elif not runs:
            level, detail = "warning", "No backup is on record. Run scripts/backup.sh."
        elif datetime.now(UTC) - runs[0].finished_at > _BACKUP_EVERY:
            level, detail = "warning", "The last backup is more than a day old."
        else:
            detail = "The last backup is less than a day old."
        return BackupView(
            level=level,
            detail=detail,
            archiving=archiving,
            last_archived_at=archived_at,
            last_failed_at=failed_at,
            failed_count=failed,
            runs=runs,
        )


_REDIS: dict[Literal["ok", "down", "not_configured"], str] = {
    "ok": "Answers.",
    "down": "Redis does not answer.",
    "not_configured": "Redis is not set up.",
}


async def _counts(session: AsyncSession) -> dict[JobStatus, int]:
    found = await session.execute(select(JobRow.status, func.count()).group_by(JobRow.status))
    known = {status: count for status, count in found}
    return {status: known.get(status.value, 0) for status in JobStatus}


def _processes(heard: Sequence[tuple[str, datetime]]) -> list[ProcessView]:
    now = datetime.now(UTC)
    views = []
    for name in sorted({process for process, _ in heard}):
        times = [at for process, at in heard if process == name and now - at < _FORGET]
        if not times:
            continue
        running = sum(now - at < _HEARD for at in times)
        views.append(
            ProcessView(
                process=name,
                level="ok" if running else "down",
                instances=running,
                heard_at=max(times),
            )
        )
    return views
