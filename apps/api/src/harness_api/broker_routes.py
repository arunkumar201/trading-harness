"""A person's own brokers, the keys for their own assistant, and the MCP address itself."""

from __future__ import annotations

from fastapi import APIRouter
from harness.brokers import Portfolio
from starlette.responses import Response
from starlette.types import Receive, Scope, Send

from harness_api import schemas
from harness_api.http import json_response
from harness_api.routes import (
    CONFIRM_ERRORS,
    CONFLICT,
    FRESH,
    TRADER,
    VIEWER,
    App,
    Id,
    api_dependencies,
    api_errors,
)

api = APIRouter(prefix="/api/v1", responses=api_errors, dependencies=api_dependencies)
BROKERS, KEYS = "brokers", "assistant keys"


@api.get("/brokers", response_model=schemas.BrokerList, dependencies=[VIEWER], tags=[BROKERS])
async def brokers(app: App) -> Response:
    return json_response(await app.brokers.view())


@api.put(
    "/brokers/{broker}/keys",
    response_model=schemas.BrokerList,
    responses=CONFLICT,
    dependencies=[TRADER, FRESH],
    tags=[BROKERS],
)
async def save_broker_keys(app: App, broker: Id, body: schemas.BrokerKeysRequest) -> Response:
    """Kept encrypted and never shown again. It ends the login made with the keys before."""
    await app.brokers.save_keys(broker, body.keys)
    return json_response(await app.brokers.view())


@api.post(
    "/brokers/{broker}/connect",
    response_model=schemas.BrokerLogin,
    responses=CONFLICT,
    dependencies=[TRADER, FRESH],
    tags=[BROKERS],
)
async def connect_broker(app: App, broker: Id) -> Response:
    """Begins a login, which has 10 minutes to come back."""
    return json_response(await app.brokers.start(broker))


@api.post(
    "/brokers/{broker}/callback",
    response_model=schemas.BrokerList,
    responses=CONFLICT,
    dependencies=[TRADER],
    tags=[BROKERS],
)
async def finish_broker_login(
    app: App, broker: Id, body: schemas.BrokerCallbackRequest
) -> Response:
    """What the broker's login sent back to the app."""
    await app.brokers.finish(broker, body.state, body.code)
    return json_response(await app.brokers.view())


@api.delete(
    "/brokers/{broker}",
    response_model=schemas.BrokerList,
    dependencies=[VIEWER],
    tags=[BROKERS],
)
async def disconnect_broker(app: App, broker: Id) -> Response:
    """Forgets the keys and the token, and ends the broker session."""
    await app.brokers.disconnect(broker)
    return json_response(await app.brokers.view())


@api.get(
    "/brokers/{broker}/portfolio",
    response_model=Portfolio,
    responses=CONFLICT,
    dependencies=[VIEWER],
    tags=[BROKERS],
)
async def broker_portfolio(app: App, broker: Id) -> Response:
    """Read from the broker now, and not stored. 409 when a login is needed first."""
    return json_response(await app.brokers.portfolio(broker))


@api.get(
    "/brokers/{broker}/orders",
    response_model=schemas.BrokerOrderList,
    responses=CONFLICT,
    dependencies=[VIEWER],
    tags=[BROKERS],
)
async def broker_orders(app: App, broker: Id) -> Response:
    """The caller's own orders made here, newest first, as the broker has them now."""
    return json_response(await app.broker_orders.orders(broker))


@api.post(
    "/brokers/{broker}/orders/preview",
    status_code=201,
    response_model=schemas.BrokerOrderView,
    responses=CONFLICT,
    dependencies=[TRADER],
    tags=[BROKERS],
)
async def preview_broker_order(app: App, broker: Id, body: schemas.BrokerOrderRequest) -> Response:
    """Runs every check and keeps a draft for 5 minutes. Nothing is sent to the broker."""
    return json_response(await app.broker_orders.preview(broker, body), 201)


@api.post(
    "/brokers/{broker}/orders/{order_id}/confirm",
    response_model=schemas.BrokerOrderView,
    responses=CONFIRM_ERRORS,
    dependencies=[TRADER, FRESH],
    tags=[BROKERS],
)
async def confirm_broker_order(app: App, broker: Id, order_id: Id) -> Response:
    """Runs every check again and sends the order, once. A repeat returns the same order. Read
    `status`: the broker may have rejected it, or it may be `unknown`."""
    return json_response(await app.broker_orders.confirm(broker, order_id))


@api.delete(
    "/brokers/{broker}/orders/{order_id}",
    response_model=schemas.BrokerOrderView,
    responses=CONFLICT,
    dependencies=[TRADER],
    tags=[BROKERS],
)
async def cancel_broker_order(app: App, broker: Id, order_id: Id) -> Response:
    """Throws a draft away, or asks the broker to cancel. Works while trading is stopped."""
    return json_response(await app.broker_orders.cancel(broker, order_id))


# Seeing and removing your own is for every role: whoever is made a viewer must be able to.
@api.get("/mcp-keys", response_model=schemas.McpKeyList, dependencies=[VIEWER], tags=[KEYS])
async def mcp_keys(app: App) -> Response:
    return json_response(await app.mcp_keys.view())


@api.post(
    "/mcp-keys",
    status_code=201,
    response_model=schemas.NewMcpKey,
    responses=CONFLICT,
    dependencies=[TRADER, FRESH],
    tags=[KEYS],
)
async def create_mcp_key(app: App, body: schemas.McpKeyRequest) -> Response:
    """The only answer with the key. It reads what you may read, and changes nothing."""
    return json_response(await app.mcp_keys.create(body.name), 201)


@api.delete(
    "/mcp-keys/{key_id}", response_model=schemas.McpKeyList, dependencies=[VIEWER], tags=[KEYS]
)
async def revoke_mcp_key(app: App, key_id: Id) -> Response:
    await app.mcp_keys.revoke(key_id)
    return json_response(await app.mcp_keys.view())


class _Mcp(Response):
    """Hands the request to the MCP library, which writes the answer itself."""

    def __init__(self, app: App) -> None:
        super().__init__()
        self._services = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self._services.mcp.handle_request(scope, receive, send)


# The key was checked before this, by the middleware: see ``app``. MCP sends its reads as POST.
@api.post("/mcp", include_in_schema=False, dependencies=[VIEWER])
async def mcp(app: App) -> Response:
    return _Mcp(app)
