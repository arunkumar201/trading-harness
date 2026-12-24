"""The brief of the evening. The worker makes it: ``worker.jobs.idea_desk``."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter
from starlette.responses import Response

from harness_api import schemas
from harness_api.http import json_response
from harness_api.routes import VIEWER, App, api_dependencies, api_errors

api = APIRouter(
    prefix="/api/v1/ideas", responses=api_errors, dependencies=api_dependencies, tags=["leads"]
)


@api.get("", response_model=schemas.IdeaBriefView, dependencies=[VIEWER])
async def ideas(app: App, day: date | None = None) -> Response:
    """The brief of ``day``, or the newest."""
    synthetic, stocks = app.provider.synthetic, app.settings.idea_desk_stocks
    brief = await app.ideas.read(synthetic, day)
    waiting = None
    if stocks and day is None:
        leads = await app.leads.read(synthetic)
        if leads is not None and (brief is None or brief.day < leads.list.day):
            waiting = leads.list.day
    return json_response(
        schemas.IdeaBriefView(synthetic=synthetic, stocks=stocks, brief=brief, waiting_day=waiting)
    )
