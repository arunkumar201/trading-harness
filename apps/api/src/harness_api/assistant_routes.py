"""What a person set up for their own assistant."""

from __future__ import annotations

from fastapi import APIRouter, Request
from starlette.responses import Response

from harness_api import schemas
from harness_api.auth.roles import caller_of
from harness_api.http import json_response
from harness_api.routes import (
    CONFLICT,
    TRADER,
    VIEWER,
    App,
    Id,
    api_dependencies,
    api_errors,
)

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


@api.get("/skills", response_model=schemas.AssistantSkillList, dependencies=[VIEWER])
async def assistant_skills(app: App, request: Request) -> Response:
    return json_response(await app.assistant_skills.list(caller_of(request).user))


@api.post(
    "/skills",
    response_model=schemas.AssistantSkillList,
    responses=CONFLICT,
    dependencies=[TRADER],
)
async def add_assistant_skill(app: App, request: Request, body: schemas.AssistantSkill) -> Response:
    return json_response(await app.assistant_skills.add(caller_of(request).user, body))


@api.put(
    "/skills/{skill_id}",
    response_model=schemas.AssistantSkillList,
    responses=CONFLICT,
    dependencies=[TRADER],
)
async def change_assistant_skill(
    app: App, request: Request, skill_id: Id, body: schemas.AssistantSkill
) -> Response:
    user = caller_of(request).user
    return json_response(await app.assistant_skills.change(user, skill_id, body))


@api.delete("/skills/{skill_id}", response_model=schemas.AssistantSkillList, dependencies=[TRADER])
async def remove_assistant_skill(app: App, request: Request, skill_id: Id) -> Response:
    return json_response(await app.assistant_skills.remove(caller_of(request).user, skill_id))


@api.get("/memory", response_model=schemas.AssistantFactList, dependencies=[VIEWER])
async def assistant_memory(app: App, request: Request) -> Response:
    return json_response(await app.assistant_memory.list(caller_of(request).user))


@api.post(
    "/memory",
    response_model=schemas.AssistantFactList,
    responses=CONFLICT,
    dependencies=[TRADER],
)
async def save_assistant_fact(app: App, request: Request, body: schemas.AssistantFact) -> Response:
    """The person's press on the card of ``propose_memory``. A fact already kept stays as it is."""
    return json_response(await app.assistant_memory.add(caller_of(request).user, body.fact))


@api.delete("/memory/{fact_id}", response_model=schemas.AssistantFactList, dependencies=[TRADER])
async def remove_assistant_fact(app: App, request: Request, fact_id: Id) -> Response:
    return json_response(await app.assistant_memory.remove(caller_of(request).user, fact_id))
