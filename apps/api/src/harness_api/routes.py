"""Every endpoint in the contract. The work is done elsewhere; this only maps HTTP to it."""

from __future__ import annotations

import asyncio
import re
from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPBearer
from harness.market import OverviewData, UnknownSymbol
from harness.paper import AccountSnapshot, OrderTicket, OrderView
from harness.research import BacktestSpec, run_backtest
from harness.tools import ToolError, ToolResult
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.responses import Response

from harness_api import schemas
from harness_api.http import ApiError, dumps, json_response
from harness_api.services import Services


def _services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


App = Annotated[Services, Depends(_services)]
Id = Annotated[str, Path(max_length=64)]

_ERRORS: dict[int | str, dict[str, Any]] = {
    status: {"model": schemas.ErrorBody} for status in (400, 401, 404, 413, 422, 500)
}
health = APIRouter(tags=["health"])
# The middleware checks the token. This only documents it in the schema.
api = APIRouter(
    prefix="/api/v1",
    responses=_ERRORS,
    dependencies=[Depends(HTTPBearer(auto_error=False, description="HARNESS_API_TOKEN"))],
)

_SYMBOL = re.compile(r"[A-Z0-9&._-]{1,32}")
_backtest_slots = asyncio.Semaphore(2)


@health.get("/healthz", response_model=schemas.Alive)
async def healthz() -> Response:
    return json_response(b'{"status":"ok"}')


@health.get("/readyz", response_model=schemas.Ready)
async def readyz(app: App) -> Response:
    async def database() -> str:
        try:
            async with asyncio.timeout(2), app.engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
        except (SQLAlchemyError, OSError, TimeoutError):
            return "down"
        return "ok"

    database_state, redis_state = await asyncio.gather(database(), app.cache.state())
    ready = database_state == "ok" and redis_state != "down"
    return json_response(
        {
            "status": "ok" if ready else "degraded",
            "checks": {"database": database_state, "redis": redis_state},
        },
        # Redis is optional, so only a missing database takes the app out of rotation.
        200 if database_state == "ok" else 503,
    )


@api.get("/services", response_model=schemas.ServicesView, tags=["services"])
async def services(app: App) -> Response:
    return json_response(
        {
            "services": await app.registry.statuses(),
            "chat": {
                "mode": "gemini" if app.chat_model_name else "commands",
                "model": app.chat_model_name,
            },
            "live_trading": False,
        }
    )


@api.get("/tools", response_model=schemas.ToolList, tags=["services"])
async def tools(app: App) -> Response:
    owner = {name: s.name for s in await app.registry.statuses() for name in s.tools}
    return json_response(
        {
            "tools": [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "effect": tool.effect,
                    "connector": owner[tool.name],
                    "input_schema": tool.input_model.model_json_schema(),
                }
                for tool in app.registry.tools()
            ]
        }
    )


@api.post("/tools/{name}", response_model=ToolResult, tags=["services"])
async def run_tool(app: App, name: Id, body: schemas.ToolRunRequest) -> Response:
    if name not in {tool.name for tool in app.registry.tools()}:
        raise ApiError(404, "not_found", "There is no tool with that name.")
    return json_response(await app.runner.run(name, body.arguments))


@api.get("/market/instruments", response_model=schemas.InstrumentList, tags=["market"])
async def instruments(app: App) -> Response:
    def compute() -> bytes:
        return dumps({"instruments": app.provider.instruments(), "meta": app.provider.meta()})

    return json_response(await app.market_cache.get("instruments", compute))


@api.get("/market/overview", response_model=OverviewData, tags=["market"])
async def overview(app: App) -> Response:
    return json_response(await app.market_cache.get("overview", app.overview_json))


@api.get("/market/bars/{symbol}", response_model=schemas.BarSeries, tags=["market"])
async def bars(app: App, symbol: Id, days: Annotated[int, Query(ge=1, le=3650)] = 180) -> Response:
    symbol = symbol.strip().upper()
    if not _SYMBOL.fullmatch(symbol):
        raise ApiError(404, "unknown_symbol", "That isn't a stock symbol.")

    def compute() -> bytes:
        since = app.provider.last_session() - timedelta(days=days)
        found, meta = app.provider.bars(symbol, start=since)
        return dumps({"symbol": symbol, "bars": found, "meta": meta})

    try:
        return json_response(await app.market_cache.get(f"bars:{symbol}:{days}", compute))
    except UnknownSymbol as error:
        raise ApiError(404, "unknown_symbol", str(error)) from error


@api.get("/intelligence/events", response_model=schemas.EventList, tags=["intelligence"])
async def events(app: App, limit: Annotated[int, Query(ge=1, le=100)] = 30) -> Response:
    reading = await app.worldmonitor.events()
    snapshot = reading.value
    return json_response(
        {
            "events": snapshot.events[:limit] if snapshot else [],
            "meta": {
                "source": app.worldmonitor.title,
                "as_of": snapshot.as_of if snapshot else None,
                "health": reading.health,
                "detail": reading.detail,
            },
        }
    )


@api.post("/research/backtests", response_model=schemas.BacktestRun, tags=["research"])
async def create_backtest(app: App, spec: BacktestSpec) -> Response:
    async with _backtest_slots:
        report = await asyncio.to_thread(run_backtest, app.provider, spec)
    return json_response(await app.backtests.save(report))


@api.get("/research/backtests", response_model=schemas.BacktestRunList, tags=["research"])
async def list_backtests(app: App) -> Response:
    return json_response({"runs": await app.backtests.list_recent()})


@api.get("/research/backtests/{run_id}", response_model=schemas.BacktestRun, tags=["research"])
async def get_backtest(app: App, run_id: Id) -> Response:
    run = await app.backtests.get(run_id)
    if run is None:
        raise ApiError(404, "not_found", "There is no backtest with that id.")
    return json_response(run)


@api.get("/paper/account", response_model=AccountSnapshot, tags=["paper"])
async def paper_account(app: App) -> Response:
    return json_response(await app.paper.snapshot())


@api.post("/paper/orders", response_model=OrderView, tags=["paper"])
async def place_order(app: App, ticket: OrderTicket) -> Response:
    try:
        return json_response(await app.paper.apply(lambda account: account.place_order(ticket)))
    except UnknownSymbol as error:
        raise ApiError(404, "unknown_symbol", str(error)) from error


@api.delete("/paper/orders/{order_id}", response_model=OrderView, tags=["paper"])
async def cancel_order(app: App, order_id: Id) -> Response:
    known = {order.id: order for order in (await app.paper.snapshot()).orders}
    if order_id not in known:
        raise ApiError(404, "not_found", "There is no paper order with that id.")
    try:
        return json_response(await app.paper.apply(lambda account: account.cancel_order(order_id)))
    except ToolError as error:
        raise ApiError(409, "conflict", str(error)) from error


@api.post("/paper/kill-switch", response_model=AccountSnapshot, tags=["paper"])
async def kill_switch(app: App, body: schemas.KillSwitchRequest) -> Response:
    reason = body.reason.strip() or None
    return json_response(
        await app.paper.apply(lambda account: account.set_kill_switch(body.engaged, reason))
    )


@api.post(
    "/chat",
    tags=["chat"],
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "Server-sent events"}},
)
async def chat(app: App, body: schemas.ChatRequest) -> Response:
    if body.conversation_id is not None and not await app.conversations.exists(
        body.conversation_id
    ):
        raise ApiError(404, "not_found", "There is no conversation with that id.")
    return StreamingResponse(
        app.chat.stream(body.conversation_id, body.message),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@api.get("/chat/conversations", response_model=schemas.ConversationList, tags=["chat"])
async def conversations(app: App) -> Response:
    return json_response({"conversations": await app.conversations.list_recent()})


@api.get(
    "/chat/conversations/{conversation_id}",
    response_model=schemas.ConversationView,
    tags=["chat"],
)
async def conversation(app: App, conversation_id: Id) -> Response:
    found = await app.conversations.get(conversation_id)
    if found is None:
        raise ApiError(404, "not_found", "There is no conversation with that id.")
    return json_response(found)
