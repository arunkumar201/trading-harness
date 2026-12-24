"""The daily leads, their record and the tests of their rules. The worker makes all three."""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Path, Query
from starlette.responses import Response

from harness_api import lead_record, schemas
from harness_api.http import ApiError, json_response
from harness_api.routes import TRADER, VIEWER, App, api_dependencies, api_errors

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


@api.post(
    "/rule-tests",
    response_model=schemas.LeadRuleTest,
    status_code=202,
    responses={200: {"model": schemas.LeadRuleTest, "description": "It was done before"}},
    dependencies=[TRADER],
)
async def start_rule_test(app: App, body: schemas.LeadRuleRequest) -> Response:
    """Test one rule on every past price, in the background. The same prices are tested once."""
    test = await app.lead_tests.start(body.rule)
    return json_response(test, 200 if test.state == "done" else 202)


@api.get("/rule-tests/{test_id}", response_model=schemas.LeadRuleTest, dependencies=[VIEWER])
async def rule_test(app: App, test_id: Annotated[str, Path(pattern="^[0-9a-f]{32}$")]) -> Response:
    test = await app.lead_tests.get(test_id)
    if test is None:
        raise ApiError(404, "not_found", "There is no test with that id.")
    return json_response(test)
