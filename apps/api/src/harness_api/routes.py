"""Every endpoint in the contract. The work is done elsewhere; this only maps HTTP to it."""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncGenerator
from dataclasses import asdict
from datetime import date, timedelta
from typing import Annotated, Any, Literal, NoReturn
from urllib.parse import quote

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPBearer
from harness.limit_use import RiskView
from harness.market import Bar, DataMeta, OverviewData, UnknownSymbol, listings
from harness.markets import currency_of
from harness.paper import AccountSnapshot, OrderView, TradingState
from harness.performance import PaperPerformance
from harness.regime import FIRST_DAY, MarketRegime, market_regime
from harness.research import BacktestSpec
from harness.screener import ScreenerData, screener
from harness.tools import Health, ToolError, ToolResult, ToolUnavailable
from harness_market import NoPrices
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from starlette.responses import Response

from harness_api import schemas
from harness_api.audit import Kind, actor_of, orders_of, read_page, user_change_of, user_of
from harness_api.auth import Access
from harness_api.auth.roles import (
    caller_of,
    check_role,
    require_fresh_login,
    require_operator,
    require_role,
    role_for,
)
from harness_api.auth.streams import while_allowed
from harness_api.billing import Meter
from harness_api.context import FIRST_ORGANISATION, Caller, Role
from harness_api.core.usa import AmericanMarket
from harness_api.db import AuditRow, ListingRow, is_database_down, is_up
from harness_api.errors import describe
from harness_api.http import DATABASE_DOWN, ApiError, dumps, json_response
from harness_api.integrations.catalogue import catalogue
from harness_api.listings.search import stored_bse
from harness_api.listings.yahoo import backup_bars
from harness_api.paper import PaperService
from harness_api.quotes import MAX_SYMBOLS, LivePrices
from harness_api.services import Services
from harness_api.setup_hints import setup_hint
from harness_api.trader_accounts import of_a_colleague
from harness_api.world_events import Wanted
from harness_api.worldmonitor.normalise import Category, Severity


def _services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


App = Annotated[Services, Depends(_services)]
Id = Annotated[str, Path(max_length=64)]
Who = Annotated[Caller, Depends(caller_of)]


def _errors(*statuses: int) -> dict[int | str, dict[str, Any]]:
    return {
        status: {"model": schemas.ErrorBody, "description": describe(status)} for status in statuses
    }


api_errors = _errors(400, 401, 403, 404, 413, 422, 429, 500, 503)
CONFLICT = _errors(409)
health = APIRouter(tags=["health"])

# What each route asks for. Only the login itself asks for no role.
VIEWER, TRADER, ADMIN = (Depends(require_role(role)) for role in Role)
FRESH = Depends(require_fresh_login)
# What concerns the whole server, so every customer on it. Any role of their own organisation will
# do: being an operator is no step above admin.
OPERATOR = [VIEWER, Depends(require_operator)]
# The web app reads alerts and their messages through these two tools.

# HTTPBearer only documents the token in the schema.
api_dependencies = [
    Depends(caller_of),
    Depends(HTTPBearer(auto_error=False, description="HARNESS_API_TOKEN")),
]
api = APIRouter(
    prefix="/api/v1",
    responses=api_errors,
    dependencies=api_dependencies,
)

_SYMBOL = re.compile(r"[A-Z0-9&._-]{1,32}")
_LISTING = re.compile(rf"(BSE:)?{_SYMBOL.pattern}")
_SYMBOLS = rf"^{_SYMBOL.pattern}(,{_SYMBOL.pattern})*$"  # RELIANCE,TCS
_CONFIRM_ERRORS = _errors(409, 410)
_FIRST_DAY, _LAST_DAY = date(2000, 1, 1), date(2100, 1, 1)
# /readyz is open to everyone, so it never gives the reason of a stop: a person may have typed it.
_BOOKS_DETAIL = {
    "pending": "The books are still being checked.",
    "differences": "The books don't match, so paper trading is stopped. Sign in to see more.",
    "unreadable": "The paper account can't be read, so paper trading is stopped.",
    "unknown": DATABASE_DOWN,
}
# The same about the account of another organisation. It doesn't say which one, or how many.
_OTHERS_DETAIL = {
    "pending": "The books of an account on this server are still being checked.",
    "differences": "The books of an account on this server don't match, so its trading is stopped.",
    "unreadable": "An account on this server can't be read, so its trading is stopped.",
    "unknown": "The accounts on this server could not be checked in time.",
}


async def _my_account(app: App) -> PaperService:
    """The one of whoever is signed in. No route takes an account from the request."""
    return await app.papers.mine()


Paper = Annotated[PaperService, Depends(_my_account)]


async def trading_now(app: Services) -> dict[str, Any]:
    try:
        async with asyncio.timeout(2):
            state, reason, books = await (await app.papers.mine()).look()
    except (SQLAlchemyError, OSError, TimeoutError) as error:
        if isinstance(error, SQLAlchemyError) and not is_database_down(error):
            raise
        return {
            "state": "HALTED",
            "reason": DATABASE_DOWN,
            "books": "unknown",
            "differences": [],
        }
    return {
        "state": state,
        "reason": reason,
        "books": books.status,
        "differences": list(books.differences),
    }


def event_stream(
    app: Services, request: Request, needed: Role, body: AsyncGenerator[bytes]
) -> StreamingResponse:
    """Server-sent events that stop within seconds of a sign-out or a lost role."""
    access: Access = request.app.state.access
    return StreamingResponse(
        while_allowed(body, lambda: access.still_allows(request, app.logins, needed)),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@health.get("/healthz", response_model=schemas.Alive)
async def healthz() -> Response:
    return json_response(b'{"status":"ok"}')


@health.get("/readyz", response_model=schemas.Ready)
async def readyz(app: App) -> Response:
    database_up, redis_state, trading, others = await asyncio.gather(
        is_up(app.engine), app.cache.state(), trading_now(app), app.other_accounts.worst()
    )
    database_state = "ok" if database_up else "down"
    ready = database_up and redis_state != "down" and trading["books"] == others == "ok"
    detail = _BOOKS_DETAIL.get(trading["books"]) or _OTHERS_DETAIL.get(others)
    return json_response(
        {
            "status": "ok" if ready else "degraded",
            "checks": {
                "database": database_state,
                "redis": redis_state,
                "books": trading["books"],
                "accounts": others,
            },
            "detail": detail,
        },
        # Redis is optional, so only a missing database takes the app out of rotation.
        200 if database_state == "ok" else 503,
    )


@api.get(
    "/preferences/layouts",
    response_model=schemas.LayoutList,
    tags=["preferences"],
    dependencies=[VIEWER],
)
async def list_layouts(app: App, request: Request) -> Response:
    return json_response({"layouts": await app.layouts.all(caller_of(request).user)})


@api.post(
    "/preferences/layouts",
    response_model=schemas.Layout,
    responses=CONFLICT,
    tags=["preferences"],
    dependencies=[TRADER],
)
async def save_layout(app: App, request: Request, body: schemas.Layout) -> Response:
    await app.layouts.save(caller_of(request).user, body)
    return json_response(body)


@api.delete("/preferences/layouts", status_code=204, tags=["preferences"], dependencies=[TRADER])
async def remove_layout(
    app: App, request: Request, name: Annotated[str, Query(max_length=60)]
) -> Response:
    await app.layouts.remove(caller_of(request).user, name)
    return Response(status_code=204)


@api.get(
    "/preferences/watchlist",
    response_model=schemas.WatchlistView,
    tags=["preferences"],
    dependencies=[VIEWER],
)
async def watchlist(app: App, request: Request) -> Response:
    return json_response(await app.watchlists.get(caller_of(request).user))


@api.post(
    "/preferences/watchlist",
    response_model=schemas.WatchlistView,
    responses=CONFLICT,
    tags=["preferences"],
    dependencies=[VIEWER],
)
async def save_watchlist(app: App, request: Request, body: schemas.WatchlistRequest) -> Response:
    """Replaces the caller's own list."""
    user = caller_of(request).user
    return json_response(await app.watchlists.save(user, body.symbols, body.version))


@api.get(
    "/preferences/workspace",
    response_model=schemas.WorkspaceView,
    tags=["preferences"],
    dependencies=[VIEWER],
)
async def workspace(app: App, request: Request) -> Response:
    return json_response(await app.workspaces.get(caller_of(request).user))


@api.post(
    "/preferences/workspace",
    response_model=schemas.WorkspaceView,
    responses=CONFLICT,
    tags=["preferences"],
    dependencies=[VIEWER],
)
async def save_workspace(app: App, request: Request, body: schemas.WorkspaceRequest) -> Response:
    """Replaces the caller's own."""
    user = caller_of(request).user
    return json_response(await app.workspaces.save(user, body.workspace, body.version))


@api.get("/services", response_model=schemas.ServicesView, tags=["services"], dependencies=[VIEWER])
async def services(app: App, who: Who) -> Response:
    # These are settings of the server, which a later customer can't reach.
    shows_setup = who.role is Role.ADMIN and who.organisation_id == FIRST_ORGANISATION
    return json_response(
        {
            "services": [
                {**s.model_dump(), "setup": setup_hint(s.name) if shows_setup else None}
                for s in await app.registry.statuses()
            ],
            "chat": {
                "mode": "gemini" if app.chat_model_name else "commands",
                "model": app.chat_model_name,
            },
            "live_trading": False,
            "trading": await trading_now(app),
        }
    )


@api.get("/tools", response_model=schemas.ToolList, tags=["services"], dependencies=[VIEWER])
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


def may_run_tool(app: App, name: Id, who: Who) -> None:
    """The role depends on the tool, so the name in the path decides it."""
    try:
        tool = app.registry.get(name)
    except ToolUnavailable:  # it is turned off, whoever asks. Every role may know that
        raise
    except ToolError:
        tool = None
    check_role(who, role_for(tool))


@api.post(
    "/tools/{name}",
    response_model=ToolResult,
    tags=["services"],
    dependencies=[VIEWER, Depends(may_run_tool)],  # most tools need more than a viewer
)
async def run_tool(app: App, name: Id, body: schemas.ToolRunRequest) -> Response:
    if not app.registry.knows(name):
        raise ApiError(404, "not_found", "There is no tool with that name.")
    try:
        return json_response(await app.runner.run(name, body.arguments))
    except ToolError as error:
        if isinstance(why := error.__cause__, ApiError) and why.code == "plan_limit":
            raise why from None  # so that the screen can tell it from a failure
        raise


@api.get(
    "/market/instruments",
    response_model=schemas.InstrumentList,
    tags=["market"],
    dependencies=[VIEWER],
)
async def instruments(app: App) -> Response:
    abroad = await app.us.instruments()

    def compute() -> bytes:
        found = [*listings(app.provider), *abroad]
        try:
            meta = app.provider.meta()
        except NoPrices:  # a fresh install has an empty list, which is no error
            meta = DataMeta(
                source="No daily prices", as_of=None, adjusted=False, synthetic=False, issues=[]
            )
        return dumps({"instruments": found, "meta": meta})

    # The cache is every customer's, and only some have the US shares.
    kept_as = "instruments:us" if abroad else "instruments"
    return json_response(await app.market_cache.get(kept_as, compute))


@api.get(
    "/market/markets", response_model=schemas.MarketsNow, tags=["market"], dependencies=[VIEWER]
)
async def markets(app: App) -> Response:
    """The markets that the caller's organisation has, and which are open now."""
    return json_response(
        schemas.MarketsNow(
            markets=[schemas.MarketNow(**asdict(market)) for market in await app.us.markets()]
        )
    )


@api.get("/market/overview", response_model=OverviewData, tags=["market"], dependencies=[VIEWER])
async def overview(app: App) -> Response:
    return json_response(await app.market_cache.get("overview", app.overview_json))


@api.get("/market/regime", response_model=MarketRegime, tags=["market"], dependencies=[VIEWER])
async def regime(app: App, as_of: Annotated[date | None, Query(ge=FIRST_DAY)] = None) -> Response:
    return json_response(
        await app.market_cache.get(
            f"regime:{as_of}", lambda: dumps(market_regime(app.provider, as_of))
        )
    )


@api.get("/market/screener", response_model=ScreenerData, tags=["market"], dependencies=[VIEWER])
async def market_screener(
    app: App,
    limit: Annotated[int, Query(ge=1, le=5000)] = 500,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> Response:
    """Figures of every stock from daily prices, in the order of the instrument list."""
    return json_response(
        await app.market_cache.get(
            f"screener:{limit}:{offset}",
            lambda: dumps(screener(app.provider, limit=limit, offset=offset)),
        )
    )


@api.get(
    "/market/bars/{symbol}",
    response_model=schemas.BarSeries,
    tags=["market"],
    dependencies=[VIEWER],
)
async def bars(
    app: App,
    symbol: Id,
    days: Annotated[int, Query(ge=1, le=3650)] = 180,
    interval: Literal["1d", schemas.Interval] = "1d",
    backup: bool = False,
) -> Response:
    """Daily bars. Any other ``interval`` gives today's from the live feed, whatever ``days``.

    ``backup``: the chart alone sets it. With no stored price, the owner's Yahoo switch may answer.
    """
    symbol = symbol.strip().upper().removeprefix("NSE:")
    if (american := await app.us.market_of(symbol)) is not None:
        return await _us_bars(app, american, symbol, days, interval)
    if not _LISTING.fullmatch(symbol):
        raise ApiError(404, "unknown_symbol", "That isn't a stock symbol.")
    if interval != "1d":
        try:
            return json_response(_live(app).bars(symbol, interval))
        except UnknownSymbol as error:
            raise ApiError(404, "unknown_symbol", str(error)) from error

    # Stored BSE prices are by scrip code, and apart from the price list that rankings read.
    provider, stored_as = await stored_bse(app, symbol) or (app.provider, symbol)

    def compute() -> bytes:
        since = provider.last_session() - timedelta(days=days)
        found, meta = provider.bars(stored_as, start=since)
        return _bars_json(symbol, found, meta)

    try:
        return json_response(await app.market_cache.get(f"bars:{symbol}:{days}", compute))
    except (UnknownSymbol, NoPrices) as error:
        if backup and (found := await backup_bars(app, symbol, days)):
            return json_response(found)
        await _refuse_unpriced(app, symbol, error)


def _bars_json(symbol: str, bars: list[Bar], meta: DataMeta) -> bytes:
    currency = currency_of(symbol)
    return dumps(
        {"symbol": symbol, "interval": "1d", "bars": bars, "currency": currency, "meta": meta}
    )


async def _us_bars(
    app: Services, market: AmericanMarket, symbol: str, days: int, interval: str
) -> Response:
    if interval != "1d":
        raise ApiError(404, "unknown_symbol", f"{symbol} has daily prices only.")

    def compute() -> bytes:
        found, meta = market.bars(symbol, market.last_session() - timedelta(days=days))
        return _bars_json(symbol, found, meta)

    try:  # only who has the market gets here, so the shared cache tells nobody else
        return json_response(await app.market_cache.get(f"bars:{symbol}:{days}", compute))
    except ToolError as error:
        raise ApiError(404, "unknown_symbol", str(error)) from error


async def _refuse_unpriced(app: Services, symbol: str, error: ToolError) -> NoReturn:
    """Says whether a symbol without prices is a listed share or no share at all. Made-up prices
    have no list beside them: there the price list is the whole market."""
    if not app.provider.synthetic:
        async with app.sessions() as session:
            listed = select(ListingRow.id).where(ListingRow.symbol == symbol).limit(1)
            if await session.scalar(listed):
                message = f"{symbol} is listed, and no price of it is stored."
                raise ApiError(404, "no_prices", message) from error
            # Before the first sync nobody knows what is listed, so say what is missing instead.
            synced = await session.scalar(select(ListingRow.id).limit(1))
        if isinstance(error, NoPrices):
            if not synced:
                raise error
            raise ApiError(404, "unknown_symbol", f"{symbol} is not a listed stock.") from error
    raise ApiError(404, "unknown_symbol", str(error)) from error


def _live(app: Services) -> LivePrices:
    if app.live is None:
        raise ApiError(404, "not_found", "There is no live price feed. Daily prices still work.")
    return app.live


Symbols = Annotated[str, Query(min_length=1, max_length=10_000)]


@api.get(
    "/market/quotes",
    response_model=schemas.QuoteBatch,
    tags=["market"],
    dependencies=[VIEWER],
)
async def quotes(app: App, symbols: Symbols) -> Response:
    """The newest live prices. ``symbols`` is a comma list, and unknown ones are left out."""
    live = _live(app)
    return json_response(live.batch(live.named(symbols)))


@api.get(
    "/market/stream",
    tags=["market"],
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "Server-sent events"}},
    dependencies=[VIEWER],
)
async def quote_stream(app: App, request: Request, symbols: Symbols) -> Response:
    """Live prices: all of ``symbols`` first, then each change."""
    live = _live(app)
    if len(set(symbols.split(","))) > MAX_SYMBOLS:
        raise ApiError(422, "invalid_request", f"Ask for at most {MAX_SYMBOLS} stocks at once.")
    stream = event_stream(app, request, Role.VIEWER, live.events(live.named(symbols)))
    who = caller_of(request)
    return live.limited(stream, f"{who.rate_key}:{who.session}")


@api.get(
    "/market/announcements",
    response_model=schemas.AnnouncementFeed,
    tags=["market"],
    dependencies=[VIEWER],
)
async def announcement_feed(
    app: App,
    symbols: Annotated[str | None, Query(max_length=6000, pattern=_SYMBOLS)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Response:
    """Several companies in one list, newest first. Without ``symbols``, every company."""
    names = symbols.split(",") if symbols else None
    found = await asyncio.to_thread(app.announcements.newest, names, limit=limit)
    return json_response(
        {
            "announcements": found.items,
            "more": found.more,
            "meta": {
                "source": found.source,
                "as_of": found.as_of,
                "synthetic": found.synthetic,
                "rejected": found.rejected,
                "issues": found.issues,
                "loaded": found.loaded,
            },
        }
    )


@api.get(
    "/market/announcements/{symbol}",
    response_model=schemas.AnnouncementList,
    tags=["market"],
    dependencies=[VIEWER],
)
async def announcements(
    app: App,
    symbol: Id,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
    as_of: date | None = None,
) -> Response:
    symbol = symbol.strip().upper()
    if not _SYMBOL.fullmatch(symbol):
        raise ApiError(404, "unknown_symbol", "That isn't a stock symbol.")
    found = await app.runner.run(
        "get_company_announcements", {"symbol": symbol, "limit": limit, "as_of": as_of}
    )
    return json_response(found.data)


@api.get(
    "/market/timeline/{symbol}",
    response_model=schemas.StockTimeline,
    tags=["market"],
    dependencies=[VIEWER],
)
async def stock_timeline(
    app: App, symbol: Id, limit: Annotated[int, Query(ge=1, le=100)] = 30
) -> Response:
    """Announcements, linked news and large price moves of one stock, newest first."""
    symbol = symbol.strip().upper().removeprefix("NSE:")
    if not _LISTING.fullmatch(symbol):
        raise ApiError(404, "unknown_symbol", "That isn't a stock symbol.")
    try:
        found = await app.runner.run("get_stock_timeline", {"symbol": symbol, "limit": limit})
    except UnknownSymbol as error:
        raise ApiError(404, "unknown_symbol", str(error)) from error
    return json_response(found.data)


@api.get(
    "/intelligence/events",
    response_model=schemas.EventList,
    tags=["intelligence"],
    dependencies=[VIEWER],
)
async def events(
    app: App,
    symbols: Annotated[str | None, Query(max_length=6000, pattern=_SYMBOLS)] = None,
    sector: Annotated[str | None, Query(min_length=1, max_length=80)] = None,
    category: Category | None = None,
    severity: Severity | None = None,
    country: Annotated[str | None, Query(pattern="^[A-Z]{2}$", description="Such as IN")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> Response:
    reading = await app.worldmonitor.events()
    if reading.value:
        # The worker does this too. Here it keeps an app without a worker, and this page, current.
        await app.world_events.save(reading.value.events)
    asked = Wanted(
        symbols=symbols.split(",") if symbols else None,
        sector=sector,
        category=category,
        severity=severity,
        country=country,
    )
    meta = {
        "source": app.worldmonitor.title,
        "as_of": reading.value.as_of if reading.value else None,
        "health": reading.health,
        "detail": reading.detail,
        "synthetic": False,
    }
    found = await app.world_events.find(asked, limit)
    # Made-up events never stand beside real ones, nor beside real prices.
    if (
        reading.health is Health.NOT_CONFIGURED
        and not found
        and not await app.world_events.has_any()
    ):
        if app.provider.synthetic:
            feed, found = await app.world_events.sample(asked, limit)
            meta |= {
                "source": feed.provider,
                "as_of": feed.as_of,
                "detail": f"{reading.detail} These headlines are made up.",
                "synthetic": True,
            }
        else:
            meta["detail"] = (
                f"{reading.detail} Made-up headlines are never shown beside real prices."
            )
    return json_response({"events": found, "meta": meta})


@api.get(
    "/intelligence/impacts",
    response_model=schemas.EventImpactList,
    tags=["intelligence"],
    dependencies=[VIEWER],
)
async def event_impacts(
    app: App,
    symbol: Annotated[str | None, Query(min_length=1, max_length=32)] = None,
    limit: Annotated[int, Query(ge=1, le=30)] = 10,
) -> Response:
    try:
        found = await app.runner.run("get_event_impacts", {"symbol": symbol, "limit": limit})
    except UnknownSymbol as error:
        raise ApiError(404, "unknown_symbol", str(error)) from error
    return json_response(
        {
            "events": found.data["events"],
            "note": found.data["note"],
            "meta": {
                "source": found.source,
                "as_of": found.as_of,
                "synthetic": found.synthetic,
                "stocks_synthetic": found.data["stocks_synthetic"],
                "detail": found.summary,
            },
        }
    )


Horizon = Annotated[int, Query(ge=1, le=250, description="Trading sessions ahead.")]


@api.get(
    "/forecasts/rankings",
    response_model=schemas.ForecastRankings,
    tags=["forecasts"],
    dependencies=[VIEWER],
)
async def forecast_rankings(
    app: App, horizon: Horizon = 5, allow_experimental: bool = False
) -> Response:
    """The newest session. Without ``allow_experimental`` only a model in use is ranked."""
    return json_response(
        await app.forecasts.rankings(horizon, allow_experimental=allow_experimental)
    )


@api.get(
    "/forecasts/stocks/{symbol}",
    response_model=schemas.StockForecasts,
    tags=["forecasts"],
    dependencies=[VIEWER],
)
async def stock_forecasts(app: App, symbol: Id, horizon: Horizon | None = None) -> Response:
    try:
        return json_response(await app.forecasts.stock(symbol, horizon))
    except UnknownSymbol as error:
        raise ApiError(404, "unknown_symbol", str(error)) from error


@api.get(
    "/forecasts/stocks/{symbol}/history",
    response_model=schemas.ForecastHistory,
    tags=["forecasts"],
    dependencies=[VIEWER],
)
async def forecast_history(
    app: App,
    symbol: Id,
    horizon: Horizon = 5,
    limit: Annotated[int, Query(ge=1, le=250)] = 60,
) -> Response:
    try:
        return json_response(await app.forecasts.history(symbol, horizon, limit))
    except UnknownSymbol as error:
        raise ApiError(404, "unknown_symbol", str(error)) from error


@api.post(
    "/research/backtests",
    response_model=schemas.BacktestRun,
    status_code=202,
    responses={200: {"model": schemas.BacktestRun, "description": "It was done before"}},
    tags=["research"],
    dependencies=[TRADER],
)
async def create_backtest(app: App, body: schemas.BacktestRequest) -> Response:
    spec = BacktestSpec.model_validate(body.model_dump(exclude={"strategy_version", "force"}))
    run = await app.backtests.start(spec, version=body.strategy_version, force=body.force)
    return json_response(run, 200 if run["state"] == "done" else 202)


@api.get(
    "/research/backtests",
    response_model=schemas.BacktestRunList,
    tags=["research"],
    dependencies=[VIEWER],
)
async def list_backtests(app: App) -> Response:
    return json_response(await app.backtests.list_recent())


@api.get(
    "/research/backtests/{run_id}",
    response_model=schemas.BacktestRun,
    tags=["research"],
    dependencies=[VIEWER],
)
async def get_backtest(app: App, run_id: Id) -> Response:
    run = await app.backtests.get(run_id)
    if run is None:
        raise ApiError(404, "not_found", "There is no backtest with that id.")
    return json_response(run)


@api.post(
    "/research/backtests/{run_id}/cancel",
    response_model=schemas.BacktestRun,
    responses=CONFLICT,
    tags=["research"],
    dependencies=[TRADER],
)
async def cancel_backtest(app: App, run_id: Id) -> Response:
    return json_response(await app.backtests.cancel(run_id))


@api.get("/paper/account", response_model=AccountSnapshot, tags=["paper"], dependencies=[VIEWER])
async def paper_account(paper: Paper) -> Response:
    return json_response(await paper.snapshot())


@api.get("/paper/risk", response_model=RiskView, tags=["paper"], dependencies=[VIEWER])
async def paper_risk(paper: Paper) -> Response:
    return json_response(await paper.risk())


@api.get(
    "/paper/performance", response_model=PaperPerformance, tags=["paper"], dependencies=[VIEWER]
)
async def paper_performance(paper: Paper) -> Response:
    return json_response(await paper.performance())


def _integration_of(row: AuditRow) -> str | None:
    if row.target is None or not row.action.startswith("integration."):
        return None
    name = row.target.removeprefix("integration:")
    known = catalogue().get(name)
    return known.title if known else name  # one that this version no longer has


@api.get("/audit", response_model=schemas.AuditPage, tags=["audit"], dependencies=[VIEWER])
async def audit_log(
    app: App,
    who: Who,
    before: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,  # as big as the column
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    person: Annotated[
        str,
        Query(max_length=40, description="The start of a name: who did it, or whom it is about."),
    ] = "",
    since: Annotated[date | None, Query(ge=_FIRST_DAY, le=_LAST_DAY)] = None,
    until: Annotated[date | None, Query(ge=_FIRST_DAY, le=_LAST_DAY)] = None,
    kind: Annotated[Kind | None, Query(description="Only this kind of entries.")] = None,
) -> Response:
    """``since`` and ``until`` are days in India, both included. What was done in a colleague's own
    account is for admins only."""
    is_admin = who.role is Role.ADMIN
    rows, following = await read_page(
        app.sessions,
        without=None if is_admin else of_a_colleague(),
        before=before,
        limit=limit,
        person=person,
        since=since,
        until=until,
        kind=kind,
    )
    entries = [
        schemas.AuditEntry(
            seq=row.seq,
            at=row.at,
            actor=actor_of(row),
            action=row.action,
            reason=row.reason,
            limits_version=row.limits_version,
            trace_id=row.trace_id,
            # A draft is its owner's alone until they confirm it.
            orders=[schemas.AuditOrder(**order) for order in orders_of(row)]
            if is_admin or row.action not in ("draft.create", "draft.dismiss")
            else [],
            user=user_of(row),
            # Like the list of users, whose roles only an admin sees.
            user_change=schemas.AuditUserChange.model_validate(change)
            if is_admin and (change := user_change_of(row))
            else None,
            integration=_integration_of(row),
        )
        for row in rows
    ]
    return json_response(schemas.AuditPage(entries=entries, next=following))


@api.get("/paper/orders", response_model=schemas.OrderList, tags=["paper"], dependencies=[VIEWER])
async def list_orders(
    paper: Paper,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(max_length=64)] = None,
) -> Response:
    """Newest first."""
    found, following = await paper.orders(limit, cursor)
    return json_response(schemas.OrderList(orders=found, next_cursor=following))


@api.post(
    "/paper/orders",
    response_model=OrderView,
    responses=CONFLICT,
    tags=["paper"],
    dependencies=[TRADER],
)
async def place_order(paper: Paper, ticket: schemas.PlaceOrderRequest) -> Response:
    try:
        return json_response(await paper.place(ticket))
    except UnknownSymbol as error:
        raise ApiError(404, "unknown_symbol", str(error)) from error


@api.delete(
    "/paper/orders/{order_id}",
    response_model=OrderView,
    responses=CONFLICT,
    tags=["paper"],
    dependencies=[TRADER],
)
async def cancel_order(paper: Paper, order_id: Id) -> Response:
    if not await paper.has_order(order_id):
        raise ApiError(404, "not_found", "There is no paper order with that id.")
    try:
        return json_response(await paper.cancel(order_id))
    except ToolError as error:
        raise ApiError(409, "conflict", str(error)) from error


@api.patch(
    "/paper/orders/{order_id}",
    response_model=OrderView,
    responses=CONFLICT,
    tags=["paper"],
    dependencies=[TRADER],
)
async def modify_order(paper: Paper, order_id: Id, body: schemas.ModifyOrderRequest) -> Response:
    if not await paper.has_order(order_id):
        raise ApiError(404, "not_found", "There is no paper order with that id.")
    try:
        changed = await paper.modify(
            order_id, quantity=body.quantity, price=body.price, trigger_price=body.trigger_price
        )
    except ToolError as error:
        raise ApiError(409, "conflict", str(error)) from error
    return json_response(changed)


@api.post(
    "/paper/reset",
    response_model=AccountSnapshot,
    responses=CONFLICT,
    tags=["paper"],
    dependencies=[ADMIN, FRESH],
)
async def reset_account(paper: Paper, body: schemas.ResetAccountRequest) -> Response:
    """Start the practice account again. Its history stays, for the audit log."""
    try:
        dollars = body.starting_dollars
        return json_response(await paper.reset(body.starting_cash, body.reason, dollars))
    except ToolError as error:
        raise ApiError(409, "conflict", str(error)) from error


@api.post(
    "/paper/kill-switch",
    response_model=AccountSnapshot,
    responses=CONFLICT,
    tags=["paper"],
    dependencies=[TRADER],
)
async def kill_switch(app: App, body: schemas.KillSwitchRequest) -> Response:
    reason = body.reason.strip() or "Stopped by you."
    return await _set_state(app, "HALTED" if body.engaged else "ACTIVE", reason)


@api.post(
    "/paper/trading-state",
    response_model=AccountSnapshot,
    responses=CONFLICT,
    tags=["paper"],
    dependencies=[TRADER],
)
async def trading_state(app: App, body: schemas.TradingStateRequest) -> Response:
    return await _set_state(app, body.state, body.reason)


@api.post(
    "/paper/limits",
    response_model=AccountSnapshot,
    responses=CONFLICT,
    tags=["paper"],
    dependencies=[ADMIN, FRESH],
)
async def set_limits(app: App, body: schemas.LimitsRequest) -> Response:
    """For every account of the organisation."""
    return json_response(await app.papers.set_limits(body.limits, body.reason))


async def _set_state(app: Services, state: TradingState, reason: str) -> Response:
    try:
        return json_response(await app.papers.set_trading_state(state, reason))
    except ToolError as error:  # such as a loss limit that is still broken
        raise ApiError(409, "conflict", str(error)) from error


@api.get("/paper/drafts", response_model=schemas.DraftList, tags=["paper"], dependencies=[VIEWER])
async def list_drafts(paper: Paper) -> Response:
    drafts = await paper.drafts.waiting()
    synthetic = paper.provider.meta().synthetic
    return json_response(
        schemas.DraftList.model_validate({"drafts": drafts, "synthetic": synthetic})
    )


@api.post(
    "/paper/drafts/{draft_id}/confirm",
    response_model=OrderView,
    responses=_CONFIRM_ERRORS,
    tags=["paper"],
    dependencies=[TRADER],
)
async def confirm_draft(paper: Paper, draft_id: Id, body: schemas.ConfirmDraftRequest) -> Response:
    try:
        return json_response(await paper.confirm(draft_id, body.draft_hash))
    except UnknownSymbol as error:
        raise ApiError(404, "unknown_symbol", str(error)) from error


@api.delete(
    "/paper/drafts/{draft_id}",
    status_code=204,
    responses=_CONFIRM_ERRORS,
    tags=["paper"],
    dependencies=[TRADER],
)
async def dismiss_draft(paper: Paper, draft_id: Id) -> Response:
    await paper.drafts.dismiss(draft_id)
    return Response(status_code=204)


@api.post(
    "/chat",
    tags=["chat"],
    response_class=StreamingResponse,
    responses={
        200: {"content": {"text/event-stream": {}}, "description": "Server-sent events"},
        **CONFLICT,
    },
    dependencies=[TRADER],
)
async def chat(app: App, request: Request, body: schemas.ChatRequest) -> Response:
    await app.limits.chat()
    if body.conversation_id is not None and not await app.conversations.exists(
        body.conversation_id
    ):
        raise ApiError(404, "not_found", "There is no conversation with that id.")
    if (
        body.conversation_id is not None
        and body.replaces is not None
        and await app.chat.keeps(body.conversation_id, body.replaces)
    ):
        raise ApiError(
            409, "conflict", "That answer made a draft or ran an order tool, so it stays."
        )
    again = body.retry or body.replaces is not None
    await app.chat.files.check(body.attachment_ids, body.conversation_id if again else None)
    if app.chat.asks_the_model(body.message):
        await app.billing.check_ai()
    async with app.billing.use(Meter.ASSISTANT_MESSAGES):
        pass  # counted when it is sent, whatever becomes of the answer
    return event_stream(
        app,
        request,
        Role.TRADER,
        app.chat.stream(
            body.conversation_id,
            body.message,
            retry=body.retry,
            replaces=body.replaces,
            attachment_ids=body.attachment_ids,
        ),
    )


@api.post(
    "/chat/attachments",
    response_model=schemas.ChatAttachment,
    tags=["chat"],
    dependencies=[TRADER],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def add_attachment(
    app: App, request: Request, name: Annotated[str, Query(min_length=1, max_length=255)]
) -> Response:
    """The body is the file itself. Its kind comes from the end of its name and its first bytes."""
    return json_response(await app.chat.files.add(name, await request.body()))


@api.get(
    "/chat/attachments/{attachment_id}",
    tags=["chat"],
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}, "description": "The file"}},
    dependencies=[VIEWER],
)
async def attachment(app: App, attachment_id: Id) -> Response:
    found = await app.chat.files.get(attachment_id)
    if found is None:
        raise ApiError(404, "not_found", "There is no file with that id.")
    shown = "inline" if found.media_type.startswith("image/") else "attachment"
    return Response(
        found.data,
        media_type=found.media_type,
        headers={"Content-Disposition": f"{shown}; filename*=UTF-8''{quote(found.name)}"},
    )


@api.delete(
    "/chat/attachments/{attachment_id}",
    status_code=204,
    tags=["chat"],
    dependencies=[TRADER],
)
async def remove_attachment(app: App, attachment_id: Id) -> Response:
    if not await app.chat.files.remove(attachment_id):
        raise ApiError(404, "not_found", "There is no file with that id.")
    return Response(status_code=204)


@api.get(
    "/chat/conversations",
    response_model=schemas.ConversationList,
    tags=["chat"],
    dependencies=[VIEWER],
)
async def conversations(app: App, search: Annotated[str, Query(max_length=100)] = "") -> Response:
    """The newest 100. ``search`` looks in the titles and in what was written."""
    return json_response({"conversations": await app.conversations.list_recent(search)})


@api.get(
    "/chat/conversations/{conversation_id}",
    response_model=schemas.ConversationView,
    tags=["chat"],
    dependencies=[VIEWER],
)
async def conversation(app: App, conversation_id: Id) -> Response:
    found = await app.conversations.get(conversation_id)
    if found is None:
        raise ApiError(404, "not_found", "There is no conversation with that id.")
    return json_response(found)


@api.patch(
    "/chat/conversations/{conversation_id}",
    response_model=schemas.ConversationSummary,
    tags=["chat"],
    dependencies=[TRADER],
)
async def rename_conversation(
    app: App, conversation_id: Id, body: schemas.RenameConversation
) -> Response:
    renamed = await app.conversations.rename(conversation_id, body.title)
    if renamed is None:
        raise ApiError(404, "not_found", "There is no conversation with that id.")
    return json_response(renamed)


@api.delete(
    "/chat/conversations/{conversation_id}",
    status_code=204,
    tags=["chat"],
    dependencies=[TRADER],
)
async def delete_conversation(app: App, conversation_id: Id) -> Response:
    if not await app.conversations.delete(conversation_id):
        raise ApiError(404, "not_found", "There is no conversation with that id.")
    return Response(status_code=204)
