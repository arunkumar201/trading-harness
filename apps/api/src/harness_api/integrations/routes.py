"""The switches over HTTP, and ``while_on``, which every route of an integration has."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Depends, Request
from starlette.responses import Response

from harness_api.http import ApiError, json_response
from harness_api.integrations import admin
from harness_api.integrations.catalogue import catalogue
from harness_api.routes import (
    CONFLICT,
    FRESH,
    OPERATOR,
    VIEWER,
    App,
    Id,
    api_dependencies,
    api_errors,
)

api = APIRouter(
    prefix="/api/v1", responses=api_errors, dependencies=api_dependencies, tags=["integrations"]
)


@dataclass(frozen=True, slots=True)
class OnlyWhileOn:
    integration: str

    async def __call__(self, request: Request) -> None:
        if not request.app.state.services.integrations.is_on(self.integration):
            title = catalogue()[self.integration].title
            raise ApiError(
                409,
                "integration_off",
                f"{title} isn't connected. Whoever runs this server can turn it on.",
            )


def while_on(integration: str) -> Any:
    """``dependencies=[VIEWER, while_on("my_id")]``: 409 ``integration_off`` while it is off.

    After the role, so that someone who may not call the route learns nothing from it."""
    return Depends(OnlyWhileOn(integration))


def added_routes() -> APIRouter:
    """The routes of every integration. Always there, so the API's schema stays the same."""
    router = APIRouter(
        prefix="/api/v1", responses=api_errors | CONFLICT, dependencies=api_dependencies
    )
    for spec in catalogue().values():
        if spec.router is not None:
            router.include_router(spec.router())
    return router


@api.get("/integrations/summary", response_model=admin.IntegrationSummaries, dependencies=[VIEWER])
async def integration_summary(app: App) -> Response:
    """What is on, as this process has it. It asks no database."""
    return json_response(admin.summaries(app))


@api.get("/integrations", response_model=admin.IntegrationList, dependencies=OPERATOR)
async def list_integrations(app: App) -> Response:
    found = await admin.views(app, list(catalogue().values()))
    return json_response(admin.IntegrationList(integrations=found))


@api.patch(
    "/integrations/{id}",
    response_model=admin.IntegrationView,
    responses=CONFLICT,
    dependencies=[*OPERATOR, FRESH],
)
async def change_integration(app: App, id: Id, body: admin.IntegrationChange) -> Response:
    await admin.change(app, id, body)
    (view,) = await admin.views(app, [admin.find(id)])
    return json_response(view)


@api.post(
    "/integrations/{id}/test",
    response_model=admin.IntegrationTestResult,
    dependencies=[*OPERATOR, FRESH],
)
async def test_integration(app: App, id: Id, body: admin.IntegrationTest) -> Response:
    """Asks the service with these settings. Nothing is saved."""
    return json_response(await admin.test(app, id, body))
