"""Loading past days: asked for by an admin, done by the worker, watched by everyone."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal, Self

from harness.calendar import IST
from harness_market.providers.exchange_files import UDIFF_FROM
from harness_market.session import CalendarGap
from pydantic import BaseModel, ConfigDict, model_validator

from harness_api.daily_prices.source import integration_of
from harness_api.data_status import SAMPLE
from harness_api.http import ApiError
from harness_api.services import Services
from harness_api.worker.jobs import share_actions
from harness_api.worker.jobs.ingest import backfill_job
from harness_api.worker.queue import Job, JobQueue, JobStatus, NewJob, utc_now

SourceName = Literal["sample", "nse", "bse"]
_KINDS = tuple(f"{name}_backfill" for name in ("sample", "nse", "bse"))
_SHOWN = 20


class BackfillRequest(BaseModel):
    """Every trading day from ``start`` to ``end``. Days that are complete are left alone."""

    model_config = ConfigDict(extra="forbid")

    source: SourceName
    start: date
    end: date

    @model_validator(mode="after")
    def _in_order(self) -> Self:
        if self.start > self.end:
            raise ValueError("start must not be after end")
        return self


class Backfill(BaseModel):
    id: str
    source: SourceName
    start: date
    end: date
    status: JobStatus
    stopping: bool
    """Someone cancelled it and the worker has not stopped yet."""
    sessions: int | None
    """Trading days in all. None until the worker has looked."""
    done: int
    not_ok: int
    """Days that gave no file or a bad one. Data status names them."""
    error: str | None
    created_at: datetime
    updated_at: datetime


class Backfills(BaseModel):
    backfills: list[Backfill]


def collected(services: Services, source: str) -> bool:
    if source == SAMPLE:
        return SAMPLE in services.settings.daily_prices
    return services.integrations.is_on(integration_of(source))


async def listed(services: Services) -> Backfills:
    """Newest first."""
    found = await JobQueue(services.sessions).newest(_KINDS, _SHOWN)
    return Backfills(backfills=[_view(job) for job in found])


async def start(services: Services, wanted: BackfillRequest) -> Backfill:
    source = wanted.source
    if not collected(services, source):
        raise ApiError(
            409, "integration_off", f"{source.upper()} prices are off. Turn them on first."
        )
    if wanted.end > utc_now().astimezone(IST).date():
        raise ApiError(422, "invalid_request", "end can't be a day still to come.")
    if source == "bse" and wanted.start < UDIFF_FROM:
        raise ApiError(422, "invalid_request", f"BSE files can be read from {UDIFF_FROM} on.")
    try:
        job = backfill_job(source, wanted.start, wanted.end)
    except (CalendarGap, ValueError) as error:
        raise ApiError(422, "invalid_request", str(error)) from None
    queue = JobQueue(services.sessions)
    await _queue(queue, job)
    if source == "nse":
        await _queue(queue, share_actions.for_days(wanted.start, wanted.end))
    return await _record(services, queue, job.key, "prices.load")


async def cancel(services: Services, backfill: str) -> Backfill:
    queue = JobQueue(services.sessions)
    job = await queue.get(backfill)
    if job is None or job.kind not in _KINDS:
        raise ApiError(404, "not_found", "There is no such backfill.")
    await queue.cancel(backfill)
    return await _record(services, queue, backfill, "prices.load_cancel")


async def _queue(queue: JobQueue, job: NewJob) -> None:
    if not await queue.run_again(job):
        await queue.restart(job.key)  # one that was cancelled. A running one goes on


async def _record(services: Services, queue: JobQueue, key: str, action: str) -> Backfill:
    async with services.sessions.begin() as session:
        await services.audit.add(session, action, target=f"backfill:{key}")
    job = await queue.get(key)
    if job is None:
        raise ApiError(404, "not_found", "There is no such backfill.")
    return _view(job)


def _view(job: Job) -> Backfill:
    progress: Any = job.progress
    active = job.status in (JobStatus.QUEUED, JobStatus.RUNNING)
    return Backfill(
        id=job.key,
        source=job.kind.removesuffix("_backfill"),  # type: ignore[arg-type]  # one of _KINDS
        start=job.payload["start"],
        end=job.payload["end"],
        status=job.status,
        stopping=active and job.cancel_requested,
        sessions=progress.get("sessions"),
        done=progress.get("done", 0),
        not_ok=progress.get("not_ok", 0),
        error=job.error,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )
