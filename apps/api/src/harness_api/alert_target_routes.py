"""Where an organisation's alerts go besides the inbox, set by its admin. See ``alert_targets``."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from starlette.responses import Response

from harness_api import schemas
from harness_api.http import json_response
from harness_api.routes import ADMIN, CONFLICT, FRESH, App, api_dependencies, api_errors


async def _rarely(app: App) -> None:
    await app.limits.message()


api = APIRouter(
    prefix="/api/v1/alert-targets",
    responses=api_errors,
    dependencies=[*api_dependencies, ADMIN],
    tags=["alerts"],
)
CHANGES = [FRESH]
SENDS = [FRESH, Depends(_rarely)]


async def _now(app: App) -> Response:
    """After a change: the alerts use it at once."""
    if app.alerts_by_organisation is not None:
        await app.alerts_by_organisation.aim()
    return json_response(await app.alert_targets.view())


@api.get("", response_model=schemas.AlertTargetList)
async def alert_targets(app: App) -> Response:
    return json_response(await app.alert_targets.view())


@api.put("/email", response_model=schemas.AlertTargetList, responses=CONFLICT, dependencies=SENDS)
async def set_email(app: App, body: schemas.EmailTargetRequest) -> Response:
    """Mails a code there. Until it comes back with the next route, no alert goes to that address."""
    await app.alert_targets.set_email(body.address)
    return await _now(app)


@api.post(
    "/email/confirm",
    response_model=schemas.AlertTargetList,
    responses=CONFLICT,
    dependencies=SENDS,
)
async def confirm_email(app: App, body: schemas.EmailCodeRequest) -> Response:
    await app.alert_targets.confirm_email(body.code)
    return await _now(app)


@api.put("/webhook", response_model=schemas.NewSigningKey, responses=CONFLICT, dependencies=SENDS)
async def set_webhook(app: App, body: schemas.WebhookTargetRequest) -> Response:
    """The only answer with the key that signs each message (https://www.standardwebhooks.com).

    409 for an address that leads into a private network."""
    key = await app.alert_targets.set_webhook(body.url.get_secret_value())
    if app.alerts_by_organisation is not None:
        await app.alerts_by_organisation.aim()
    return json_response({**await app.alert_targets.view(), "signing_key": key})


@api.put(
    "/telegram", response_model=schemas.AlertTargetList, responses=CONFLICT, dependencies=CHANGES
)
async def set_telegram(app: App, body: schemas.TelegramTargetRequest) -> Response:
    await app.alert_targets.set_telegram(body.bot_token.get_secret_value(), body.chat_id)
    return await _now(app)


@api.patch("/{channel}", response_model=schemas.AlertTargetList, dependencies=CHANGES)
async def switch_target(
    app: App, channel: schemas.ChannelName, body: schemas.TargetSwitchRequest
) -> Response:
    await app.alert_targets.switch(channel, body.enabled)
    return await _now(app)


@api.delete("/{channel}", response_model=schemas.AlertTargetList, dependencies=CHANGES)
async def remove_target(app: App, channel: schemas.ChannelName) -> Response:
    await app.alert_targets.remove(channel)
    return await _now(app)


@api.post("/{channel}/test", status_code=204, responses=CONFLICT, dependencies=SENDS)
async def test_target(app: App, channel: schemas.ChannelName) -> Response:
    """Sends a message now. 409 says why it did not arrive."""
    await app.alert_targets.test(channel)
    return Response(status_code=204)
