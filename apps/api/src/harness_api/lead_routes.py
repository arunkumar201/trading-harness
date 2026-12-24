"""The daily leads and their record. Read only: the worker saves them."""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query
from starlette.responses import Response

from harness_api import lead_record, schemas
from harness_api.http import json_response
from harness_api.routes import VIEWER, App, api_dependencies, api_errors

api = APIRouter(
    prefix="/api/v1/leads", responses=api_errors, dependencies=api_dependencies, tags=["leads"]
)


@api.get("", response_model=schemas.LeadsView, dependencies=[VIEWER])
async def leads(app: App, day: date | None = None) -> Response:
    """The list of ``day``, or the newest. ``day`` is null when nothing is saved."""
    synthetic = app.provider.synthetic
    saved = await app.leads.read(synthetic, day)
    unlisted = None
    if saved is not None and day is None:
        newest = await asyncio.to_thread(app.provider.last_session)
        unlisted = newest if newest > saved.list.day else None
    if saved is None:
        return json_response(schemas.LeadsView(day=None, synthetic=synthetic))
    names = {i.symbol: i.name for i in await asyncio.to_thread(app.provider.instruments)}
    found = [
        schemas.LeadView(
            **lead.model_dump(),
            symbol=(symbol := lead.instrument_id.partition(":")[2]),
            name=names.get(symbol, ""),
        )
        for lead in saved.list.leads
    ]
    return json_response(
        schemas.LeadsView(
            day=saved.list.day,
            synthetic=synthetic,
            recorded_at=saved.recorded_at,
            unlisted_day=unlisted,
            leads=found,
            issues=list(saved.list.issues),
        )
    )


@api.get("/record", response_model=schemas.LeadRecordView, dependencies=[VIEWER])
async def record(
    app: App,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Response:
    """Every past lead, newest first, and totals over all of them."""
    days = await app.leads.all(app.provider.synthetic)
    return json_response(
        await asyncio.to_thread(lead_record.record, days, app.provider, limit=limit, offset=offset)
    )
