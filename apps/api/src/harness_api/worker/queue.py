"""The jobs table as a queue. One key is one job, however often it is asked for.

A worker holds a job for a short time, its lease, and keeps renewing it. When the worker dies, the
lease lapses and another worker takes the job. Works on PostgreSQL and SQLite.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Mapping
from contextlib import asynccontextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Literal

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from harness_api.db import JobRow, Sessions
from harness_api.tenancy import across, current_organisation

_KEY_LENGTH = 64
_ERROR_LENGTH = 1000


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class NewJob:
    key: str  # what to do, for example nse_daily:2026-12-21
    kind: str  # which function does it
    payload: Mapping[str, Any] = field(default_factory=dict)
    run_after: datetime | None = None  # None is now
    organisation_id: str | None = None  # whose it is; None is the platform's own


@dataclass(frozen=True, slots=True)
class Job:
    key: str
    kind: str
    payload: dict[str, Any]
    status: JobStatus
    attempts: int
    progress: dict[str, Any]
    cancel_requested: bool
    run_after: datetime
    owner: str | None
    error: str | None
    created_at: datetime
    updated_at: datetime
    organisation_id: str | None = None


Beat = Literal["ok", "cancel", "lost"]
Record = Callable[[AsyncSession], Awaitable[None]]
"""Writes who did it, in the transaction of the change. Not called when nothing changed."""


def utc_now() -> datetime:
    return datetime.now(UTC)


class JobQueue:
    """Leases compare times from ``clock``, so workers on several machines need synced clocks.

    This is the workers' view: the jobs of everybody. What a person asks for goes through ``ours``.
    """

    def __init__(
        self,
        sessions: Sessions,
        *,
        clock: Callable[[], datetime] = utc_now,
        lease_seconds: float = 30.0,
        max_attempts: int = 5,
        only_ours: bool = False,
    ) -> None:
        self._sessions = sessions
        self._clock = clock
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts
        self._only_ours = only_ours

    @classmethod
    def ours(cls, sessions: Sessions) -> JobQueue:
        """Only the jobs of the caller's organisation, and new ones are its own."""
        return cls(sessions, only_ours=True)

    @asynccontextmanager
    async def _session(self, *, write: bool = True) -> AsyncIterator[AsyncSession]:
        with nullcontext() if self._only_ours else across("jobs"):
            async with self._sessions.begin() if write else self._sessions() as session:
                yield session

    async def add(self, job: NewJob) -> bool:
        """Queue a job. False, and nothing changes, when its key was used before."""
        if not 0 < len(job.key) <= _KEY_LENGTH:
            raise ValueError(f"A job key has 1 to {_KEY_LENGTH} characters: {job.key!r}")
        now = self._clock()
        values = {
            "id": job.key,
            "kind": job.kind,
            "payload": dict(job.payload),
            "status": JobStatus.QUEUED,
            "attempts": 0,
            "run_after": job.run_after or now,
            "created_at": now,
            "updated_at": now,
            "organisation_id": current_organisation() if self._only_ours else job.organisation_id,
        }
        async with self._session() as session:
            on_postgres = session.get_bind().dialect.name == "postgresql"
            insert = postgresql.insert if on_postgres else sqlite.insert
            added = await session.scalars(
                insert(JobRow).values(values).on_conflict_do_nothing().returning(JobRow.id)
            )
            return added.first() is not None

    async def run_again(self, job: NewJob) -> bool:
        """Queue a job also when its key was used before, if that run has ended.

        A job that someone cancelled stays cancelled.
        """
        if await self.add(job):
            return True
        now = self._clock()
        async with self._session() as session:
            again = await session.scalar(
                update(JobRow)
                .where(JobRow.id == job.key, JobRow.status.in_([JobStatus.DONE, JobStatus.FAILED]))
                .values(
                    status=JobStatus.QUEUED,
                    payload=dict(job.payload),
                    attempts=0,
                    progress={},
                    cancel_requested=False,
                    run_after=job.run_after or now,
                    error=None,
                    updated_at=now,
                )
                .returning(JobRow.id)
                .execution_options(synchronize_session=False)
            )
            return again is not None

    async def is_active(self, kind: str) -> bool:
        """Whether a job of this kind waits or runs."""
        active = JobRow.status.in_([JobStatus.QUEUED, JobStatus.RUNNING])
        async with self._session(write=False) as session:
            found = await session.scalar(
                select(JobRow.id).where(JobRow.kind == kind, active).limit(1)
            )
            return found is not None

    async def get(self, key: str) -> Job | None:
        async with self._session(write=False) as session:
            row = await session.get(JobRow, key)
            return None if row is None else _job(row)

    async def restart(self, key: str, record: Record | None = None) -> bool:
        """Queue a failed or cancelled job again, as if it were new. False when it is neither."""
        now = self._clock()
        ended = (JobStatus.FAILED, JobStatus.CANCELLED)
        async with self._session() as session:
            queued = await session.scalar(
                update(JobRow)
                .where(JobRow.id == key, JobRow.status.in_(ended))
                .values(
                    status=JobStatus.QUEUED,
                    attempts=0,
                    progress={},
                    cancel_requested=False,
                    run_after=now,
                    error=None,
                    created_at=now,
                    updated_at=now,
                )
                .returning(JobRow.id)
                .execution_options(synchronize_session=False)
            )
            if queued is not None and record is not None:
                await record(session)
            return queued is not None

    async def unfinished(self, kind: str, ended_since: datetime) -> list[Job]:
        """Jobs that wait or run, and those that failed or were cancelled since then, newest
        first."""
        active = JobRow.status.in_((JobStatus.QUEUED, JobStatus.RUNNING))
        ended = JobRow.status.in_((JobStatus.FAILED, JobStatus.CANCELLED))
        query = (
            select(JobRow)
            .where(JobRow.kind == kind, or_(active, and_(ended, JobRow.updated_at >= ended_since)))
            .order_by(JobRow.created_at.desc(), JobRow.id)
        )
        async with self._session(write=False) as session:
            return [_job(row) for row in await session.scalars(query)]

    async def newest(self, kinds: Collection[str], limit: int) -> list[Job]:
        """The jobs of these kinds that were asked for last, in any state."""
        query = select(JobRow).where(JobRow.kind.in_(kinds))
        query = query.order_by(JobRow.created_at.desc(), JobRow.id).limit(limit)
        async with self._session(write=False) as session:
            return [_job(row) for row in await session.scalars(query)]

    async def claim(self, kinds: Collection[str]) -> Job | None:
        """Take the job of these kinds that waits longest, or one whose worker has died."""
        if not kinds:
            return None
        now = self._clock()
        mine = JobRow.kind.in_(kinds)
        lapsed = and_(JobRow.status == JobStatus.RUNNING, JobRow.lease_until <= now)
        used_up = JobRow.attempts >= self.max_attempts
        waiting = and_(JobRow.status == JobStatus.QUEUED, JobRow.run_after <= now)
        others = aliased(JobRow)
        running = (
            select(func.count())
            .select_from(others)
            .where(
                others.organisation_id == JobRow.organisation_id,
                others.status == JobStatus.RUNNING,
                others.lease_until > now,
            )
            .correlate(JobRow)
            .scalar_subquery()
        )
        # PostgreSQL locks the row it picks and skips rows that other workers are taking. SQLite
        # leaves the FOR UPDATE out, because there one writer works at a time.
        oldest = (
            select(JobRow.id)
            .where(mine, or_(waiting, lapsed))
            # Whoever has the least running goes first, so one customer's queue can't hold up
            # another's. The platform's own work counts as nobody's and never waits for them.
            .order_by(running, JobRow.run_after, JobRow.id)
            .limit(1)
            .with_for_update(skip_locked=True, of=JobRow)
            .scalar_subquery()
        )
        async with self._session() as session:
            # First end the jobs whose worker died and that must not run again.
            await session.execute(
                update(JobRow)
                .where(mine, lapsed, or_(JobRow.cancel_requested, used_up))
                .values(
                    status=case(
                        (JobRow.cancel_requested, JobStatus.CANCELLED.value),
                        else_=JobStatus.FAILED.value,
                    ),
                    error=case(
                        (JobRow.cancel_requested, JobRow.error),
                        else_=f"Its worker stopped {self.max_attempts} times before it was done.",
                    ),
                    lease_until=None,
                    updated_at=now,
                )
                .execution_options(synchronize_session=False)
            )
            row = await session.scalar(
                update(JobRow)
                .where(JobRow.id == oldest)
                .values(
                    status=JobStatus.RUNNING,
                    # New for each run, so a run that lost its job can't write to the next one.
                    owner=uuid.uuid4().hex,
                    lease_until=now + timedelta(seconds=self.lease_seconds),
                    attempts=JobRow.attempts + 1,
                    updated_at=now,
                )
                .returning(JobRow)
                .execution_options(synchronize_session=False)
            )
            return None if row is None else _job(row)

    async def beat(self, job: Job) -> Beat:
        """Renew the lease. ``lost`` means that the job has ended or that another run has it."""
        lease_until = self._clock() + timedelta(seconds=self.lease_seconds)
        cancel = await self._write(job, lease_until=lease_until)
        if cancel is None:
            return "lost"
        return "cancel" if cancel else "ok"

    async def save_progress(self, job: Job, progress: Mapping[str, Any]) -> bool:
        """False, and nothing written, when this run no longer has the job."""
        return await self._write(job, progress=dict(progress)) is not None

    async def end(self, job: Job, status: JobStatus, error: str | None = None) -> bool:
        """False, and nothing written, when this run no longer has the job."""
        written = await self._write(job, status=status, error=_short(error), lease_until=None)
        return written is not None

    async def put_back(
        self, job: Job, wait: timedelta, error: str | None = None, *, count: bool
    ) -> bool:
        """Queue it to run again after ``wait``. ``count`` is whether this run was an attempt."""
        written = await self._write(
            job,
            # Someone may have asked to cancel it since the last beat.
            status=case(
                (JobRow.cancel_requested, JobStatus.CANCELLED.value),
                else_=JobStatus.QUEUED.value,
            ),
            run_after=self._clock() + wait,
            attempts=job.attempts if count else job.attempts - 1,
            error=_short(error),
            lease_until=None,
        )
        return written is not None

    async def cancel(self, key: str, record: Record | None = None) -> Job | None:
        """A waiting job ends at once. A running one is told at its next beat."""
        waiting = JobRow.status == JobStatus.QUEUED
        async with self._session() as session:
            # One statement, so no worker can take the job between a look and the write.
            told = await session.scalar(
                update(JobRow)
                .where(JobRow.id == key, JobRow.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]))
                .values(
                    status=case((waiting, JobStatus.CANCELLED.value), else_=JobRow.status),
                    cancel_requested=True,
                    updated_at=self._clock(),
                )
                .returning(JobRow.id)
                .execution_options(synchronize_session=False)
            )
            if told is not None and record is not None:
                await record(session)
        return await self.get(key)

    async def _write(self, job: Job, **values: Any) -> bool | None:
        """Write if this run still has the job, in one statement.

        Returns whether someone asked to cancel it, or None when nothing was written.
        """
        async with self._session() as session:
            cancel: bool | None = await session.scalar(
                update(JobRow)
                .where(
                    JobRow.id == job.key,
                    JobRow.owner == job.owner,
                    JobRow.status == JobStatus.RUNNING,
                )
                .values(**values, updated_at=self._clock())
                .returning(JobRow.cancel_requested)
                .execution_options(synchronize_session=False)
            )
            return cancel


def _short(error: str | None) -> str | None:
    # PostgreSQL can't store a NUL character, and an error may quote a file.
    return None if error is None else error.replace("\0", "")[:_ERROR_LENGTH]


def _job(row: JobRow) -> Job:
    return Job(
        key=row.id,
        kind=row.kind,
        payload=row.payload,
        status=JobStatus(row.status),
        attempts=row.attempts,
        progress=row.progress,
        cancel_requested=row.cancel_requested,
        run_after=row.run_after,
        owner=row.owner,
        error=row.error,
        created_at=row.created_at,
        updated_at=row.updated_at,
        organisation_id=row.organisation_id,
    )
