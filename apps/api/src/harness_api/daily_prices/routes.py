"""``/data``: how complete the collected prices are, and loading past days."""

from __future__ import annotations

from fastapi import APIRouter
from starlette.responses import Response

from harness_api import schemas
from harness_api.daily_prices import backfills
from harness_api.data_status import ANNOUNCEMENTS, SOURCES, daily_status, sources_with_days
from harness_api.http import json_response
from harness_api.routes import CONFLICT, OPERATOR, VIEWER, App, Id, api_dependencies, api_errors
from harness_api.worker.queue import utc_now

api = APIRouter(
    prefix="/api/v1/data", responses=api_errors, dependencies=api_dependencies, tags=["market"]
)


@api.get("/status", response_model=schemas.DataStatus, dependencies=[VIEWER])
async def data_status(app: App) -> Response:
    """Every source that is collected, and those that were and still have days in the store.

    Company announcements are listed too, though they are not prices and have no backfills.
    """
    stored = await sources_with_days(app.sessions)
    names = [name for name in SOURCES if name in stored or backfills.collected(app, name)]
    news = app.settings.announcements_sync
    if news or ANNOUNCEMENTS in stored:
        names.append(ANNOUNCEMENTS)
    shown = {"bhavcopy": "nse"}.get(app.settings.market_provider)
    found = [
        status
        | {
            "collecting": news
            if status["source"] == ANNOUNCEMENTS
            else backfills.collected(app, status["source"]),
            "on_screen": status["source"] == shown,
        }
        for status in await daily_status(app.sessions, names, utc_now())
    ]
    return json_response({"sources": found})


@api.get("/backfills", response_model=backfills.Backfills, dependencies=[VIEWER])
async def list_backfills(app: App) -> Response:
    """The newest 20."""
    return json_response(await backfills.listed(app))


@api.post(
    "/backfills", response_model=backfills.Backfill, responses=CONFLICT, dependencies=OPERATOR
)
async def start_backfill(app: App, body: backfills.BackfillRequest) -> Response:
    """Asking again is safe. To retry one day, give it as both ``start`` and ``end``."""
    return json_response(await backfills.start(app, body))


@api.post("/backfills/{id}/cancel", response_model=backfills.Backfill, dependencies=OPERATOR)
async def cancel_backfill(app: App, id: Id) -> Response:
    return json_response(await backfills.cancel(app, id))
