"""The plan and what is used of it, for the customer's admin."""

from __future__ import annotations

from fastapi import APIRouter
from starlette.responses import Response

from harness_api import schemas
from harness_api.http import json_response
from harness_api.routes import ADMIN, CONFLICT, FRESH, App, api_dependencies, api_errors

api = APIRouter(
    prefix="/api/v1", responses=api_errors, dependencies=api_dependencies, tags=["billing"]
)


@api.get("/billing", response_model=schemas.BillingView, dependencies=[ADMIN])
async def billing(app: App) -> Response:
    return json_response(await app.billing.view())


@api.post(
    "/billing/plan",
    response_model=schemas.BillingView,
    responses=CONFLICT,
    dependencies=[ADMIN, FRESH],
)
async def change_plan(app: App, body: schemas.PlanRequest) -> Response:
    """The answer still has the old plan when the billing provider has to confirm the change."""
    await app.billing.change_plan(body.plan)
    return json_response(await app.billing.view())
