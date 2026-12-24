"""What a person set up for their own assistant."""

from __future__ import annotations

from fastapi import APIRouter, Request
from starlette.responses import Response

from harness_api import schemas
from harness_api.auth.roles import caller_of
from harness_api.http import json_response
from harness_api.routes import TRADER, VIEWER, App, Id, api_dependencies, api_errors

api = APIRouter(
    prefix="/api/v1/assistant",
    responses=api_errors,
    dependencies=api_dependencies,
    tags=["assistant"],
)


@api.get("/settings", response_model=schemas.AssistantSettingsView, dependencies=[VIEWER])
async def assistant_settings(app: App, request: Request) -> Response:
    return json_response(await app.assistant_settings.get(caller_of(request).user))


@api.put("/settings", response_model=schemas.AssistantSettingsView, dependencies=[TRADER])
async def save_assistant_settings(
    app: App, request: Request, body: schemas.AssistantSettings
) -> Response:
    """Replaces the caller's own."""
    user = caller_of(request).user
    return json_response(await app.assistant_settings.save(user, body))


@api.get("/tools", response_model=schemas.AssistantToolList, dependencies=[VIEWER])
async def assistant_tools(app: App, request: Request) -> Response:
    return json_response(await app.assistant_settings.tools(caller_of(request).user))


@api.put("/tools/{name}", response_model=schemas.AssistantToolList, dependencies=[TRADER])
async def switch_assistant_tool(
    app: App, request: Request, name: Id, body: schemas.AssistantToolSwitch
) -> Response:
    """For the caller's chats and goal runs. A tool that is off is refused."""
    user = caller_of(request).user
    return json_response(await app.assistant_settings.switch(user, name, body.on))
