"""Whether the caller gets the evening's leads by e-mail. ``lead_messages`` sends them."""

from __future__ import annotations

from fastapi import APIRouter
from starlette.responses import Response

from harness_api import schemas
from harness_api.http import json_response
from harness_api.routes import CONFLICT, TRADER, VIEWER, App, api_dependencies, api_errors

api = APIRouter(
    prefix="/api/v1/lead-messages",
    responses=api_errors,
    dependencies=api_dependencies,
    tags=["leads"],
)


@api.get("", response_model=schemas.LeadMessagesView, dependencies=[VIEWER])
async def lead_messages(app: App) -> Response:
    return json_response(await app.lead_messages.view())


@api.put("", response_model=schemas.LeadMessagesView, responses=CONFLICT, dependencies=[TRADER])
async def choose_lead_messages(app: App, body: schemas.LeadMessagesRequest) -> Response:
    """Turn it on or off for yourself."""
    await app.lead_messages.choose(body.on, body.when_empty)
    return json_response(await app.lead_messages.view())
