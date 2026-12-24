"""Which alerts reach the caller, and how. See ``personal_alerts``."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from starlette.responses import Response

from harness_api import schemas
from harness_api.http import json_response
from harness_api.routes import CONFLICT, VIEWER, App, api_dependencies, api_errors


async def _rarely(app: App) -> None:
    await app.limits.message()


api = APIRouter(
    prefix="/api/v1/account/alerts",
    responses=api_errors | CONFLICT,
    dependencies=[*api_dependencies, VIEWER],
    tags=["alerts"],
)
SENDS = [Depends(_rarely)]


async def _newest(app: App) -> int:
    every = app.alerts_by_organisation
    return 0 if every is None else await every.newest_message()


@api.get("", response_model=schemas.AlertChoicesView)
async def alert_choices(app: App) -> Response:
    return json_response(await app.personal_alerts.view())


@api.put("", response_model=schemas.AlertChoicesView)
async def save_alert_choices(app: App, body: schemas.AlertChoicesRequest) -> Response:
    """Replaces the caller's own. 422 for hiding what the app always shows."""
    await app.personal_alerts.save(body, await _newest(app))
    return json_response(await app.personal_alerts.view())


@api.post("/email", response_model=schemas.AlertChoicesView, dependencies=SENDS)
async def send_alert_code(app: App) -> Response:
    """Mails a code to the address of the caller. Until it comes back, no alert goes there."""
    await app.personal_alerts.send_code(await _newest(app))
    return json_response(await app.personal_alerts.view())


@api.post("/email/confirm", response_model=schemas.AlertChoicesView, dependencies=SENDS)
async def confirm_alert_address(app: App, body: schemas.EmailCodeRequest) -> Response:
    await app.personal_alerts.confirm(body.code)
    return json_response(await app.personal_alerts.view())
