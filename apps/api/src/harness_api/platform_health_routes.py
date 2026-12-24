"""Platform health over HTTP. For an operator only: it names what runs and what went wrong."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from starlette.responses import Response

from harness_api import platform_health as health
from harness_api.http import json_response
from harness_api.platform_health import PlatformHealth
from harness_api.routes import CONFLICT, FRESH, OPERATOR, App, api_dependencies, api_errors
from harness_api.worker.queue import JobStatus

api = APIRouter(
    prefix="/api/v1/platform",
    responses=api_errors,
    dependencies=[*api_dependencies, *OPERATOR],
    tags=["platform"],
)


async def _health(app: App) -> PlatformHealth:
    return PlatformHealth(app.sessions, app.cache, app.audit)


Platform = Annotated[PlatformHealth, Depends(_health)]
Key = Annotated[str, Path(max_length=64)]


@api.get("/health", response_model=health.Overview)
async def overview(platform: Platform) -> Response:
    return json_response(await platform.overview())


@api.get("/jobs", response_model=health.JobPage)
async def jobs(
    platform: Platform,
    status: JobStatus | None = None,
    kind: Annotated[str | None, Query(max_length=64)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Response:
    return json_response(await platform.jobs(status, kind, offset=offset, limit=limit))


@api.post(
    "/jobs/{key}/retry", response_model=health.JobView, responses=CONFLICT, dependencies=[FRESH]
)
async def retry_job(platform: Platform, key: Key) -> Response:
    """Runs a failed or cancelled job again from the start."""
    return json_response(await platform.retry(key))


@api.post(
    "/jobs/{key}/cancel", response_model=health.JobView, responses=CONFLICT, dependencies=[FRESH]
)
async def cancel_job(platform: Platform, key: Key) -> Response:
    """A waiting job ends at once, a running one within seconds."""
    return json_response(await platform.cancel(key))


@api.get("/events", response_model=health.EventPage)
async def events(
    platform: Platform,
    waiting: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> Response:
    return json_response(await platform.events(only_waiting=waiting, limit=limit))


@api.get("/backups", response_model=health.BackupView)
async def backups(platform: Platform) -> Response:
    return json_response(await platform.backups())
