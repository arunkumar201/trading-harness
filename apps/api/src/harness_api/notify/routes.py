"""A person's notifications, and the webhooks of their organisation."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from starlette.responses import Response

from harness_api.context import Role
from harness_api.http import json_response
from harness_api.notify.schemas import (
    KeyRequest,
    NewWebhook,
    NotificationPage,
    ReadRequest,
    Unread,
    WebhookChange,
    WebhookDeliveries,
    WebhookKey,
    WebhookList,
    WebhookRequest,
    WebhookTest,
)
from harness_api.routes import (
    ADMIN,
    CONFLICT,
    FRESH,
    VIEWER,
    App,
    Id,
    api_dependencies,
    api_errors,
    event_stream,
)

Number = Annotated[int | None, Query(ge=0, le=2**62)]


async def _rarely(app: App) -> None:
    await app.limits.webhook()


CHANGES = [ADMIN, FRESH]
SENDS = [*CHANGES, Depends(_rarely)]

api = APIRouter(prefix="/api/v1", responses=api_errors, dependencies=api_dependencies)


# --- notifications ----------------------------------------------------------------------------


@api.get(
    "/notifications",
    response_model=NotificationPage,
    tags=["notifications"],
    dependencies=[VIEWER],
)
async def notifications(
    app: App,
    before: Number = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    unread: bool = False,
) -> Response:
    """The caller's own, newest first. Kept for 90 days."""
    return json_response(await app.feed.page(before=before, limit=limit, unread=unread))


@api.post(
    "/notifications/read", response_model=Unread, tags=["notifications"], dependencies=[VIEWER]
)
async def read_notifications(app: App, body: ReadRequest) -> Response:
    """Mark some, or all up to one, as read."""
    return json_response({"unread": await app.feed.read(body.ids or (), body.up_to)})


@api.get(
    "/notifications/stream",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {"text/event-stream": {}},
            "description": "Server-sent events: `notification` (NotificationView, with its `seq` "
            "as the id) and `unread` (Unread)",
        }
    },
    tags=["notifications"],
    dependencies=[VIEWER],
)
async def notification_stream(
    app: App,
    request: Request,
    after: Number = None,
    last_event_id: Annotated[str | None, Header(max_length=20)] = None,
) -> Response:
    """New ones as they come, and the number of unread ones first. A browser that reconnects sends
    the id of the last one by itself, and gets what it missed."""
    if last_event_id is not None and last_event_id.isdecimal():
        after = min(int(last_event_id), 2**62)
    return event_stream(app, request, Role.VIEWER, app.feed.follow(after))


# --- webhooks ---------------------------------------------------------------------------------


@api.get("/webhooks", response_model=WebhookList, tags=["webhooks"], dependencies=[ADMIN])
async def webhooks(app: App) -> Response:
    return json_response(await app.webhooks.view())


@api.post(
    "/webhooks",
    status_code=201,
    response_model=NewWebhook,
    responses=CONFLICT,
    tags=["webhooks"],
    dependencies=SENDS,
)
async def create_webhook(app: App, body: WebhookRequest) -> Response:
    """The only answer with the key that signs each message (https://www.standardwebhooks.com).

    409 for an address that leads into a private network."""
    made, key = await app.webhooks.create(body.url.get_secret_value(), body.events, body.name)
    return json_response({**await app.webhooks.view(), "id": made, "signing_key": key}, 201)


@api.patch(
    "/webhooks/{webhook_id}", response_model=WebhookList, tags=["webhooks"], dependencies=CHANGES
)
async def change_webhook(app: App, webhook_id: Id, body: WebhookChange) -> Response:
    """Switched off, its waiting messages are dropped."""
    await app.webhooks.change(webhook_id, enabled=body.enabled, events=body.events, name=body.name)
    return json_response(await app.webhooks.view())


@api.delete(
    "/webhooks/{webhook_id}", response_model=WebhookList, tags=["webhooks"], dependencies=CHANGES
)
async def remove_webhook(app: App, webhook_id: Id) -> Response:
    """With its log."""
    await app.webhooks.remove(webhook_id)
    return json_response(await app.webhooks.view())


@api.post(
    "/webhooks/{webhook_id}/key",
    response_model=WebhookKey,
    responses=CONFLICT,
    tags=["webhooks"],
    dependencies=CHANGES,
)
async def new_webhook_key(app: App, webhook_id: Id, body: KeyRequest) -> Response:
    """A new signing key, shown this once. The old one signs beside it for a day, or ends now."""
    key = await app.webhooks.new_key(webhook_id, end_old_now=body.end_old_now)
    return json_response({"signing_key": key})


@api.post(
    "/webhooks/{webhook_id}/test",
    status_code=202,
    response_model=WebhookTest,
    responses=CONFLICT,
    tags=["webhooks"],
    dependencies=SENDS,
)
async def test_webhook(app: App, webhook_id: Id) -> Response:
    """Sends a message of the type `webhook.test.v1`. How it went is in the log."""
    return json_response({"delivery_id": await app.webhooks.test(webhook_id)}, 202)


@api.get(
    "/webhooks/{webhook_id}/deliveries",
    response_model=WebhookDeliveries,
    tags=["webhooks"],
    dependencies=[ADMIN],
)
async def webhook_deliveries(app: App, webhook_id: Id, before: Number = None) -> Response:
    """What was sent and how each try went, newest first, 50 at a time. Kept for 30 days."""
    return json_response(await app.webhooks.deliveries(webhook_id, before))


@api.post(
    "/webhooks/{webhook_id}/deliveries/{delivery_id}/again",
    status_code=202,
    response_model=WebhookTest,
    responses=CONFLICT,
    tags=["webhooks"],
    dependencies=SENDS,
)
async def send_webhook_again(app: App, webhook_id: Id, delivery_id: Id) -> Response:
    """The same message with the same id. 409 while it still waits."""
    await app.webhooks.again(webhook_id, delivery_id)
    return json_response({"delivery_id": delivery_id}, 202)
