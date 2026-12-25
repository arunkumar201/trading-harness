"""Puts the app together."""

from __future__ import annotations

import asyncio
import gc
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from prometheus_client import CONTENT_TYPE_LATEST
from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.types import Scope

from harness_api import (
    account_routes,
    alert_target_routes,
    assistant_routes,
    broker_routes,
    company_routes,
    goal_routes,
    idea_routes,
    lead_message_routes,
    lead_routes,
    platform_health_routes,
    platform_routes,
    routes,
    trust_routes,
)
from harness_api.ai import routes as ai_routes
from harness_api.auth import IDLE_HEADER, Access, client_key
from harness_api.billing import routes as billing_routes
from harness_api.context import Caller
from harness_api.daily_prices import routes as data_routes
from harness_api.http import RequestMiddleware, install_error_handlers, route_path
from harness_api.integrations import routes as integration_routes
from harness_api.listings import routes as listing_routes
from harness_api.mcp_keys import PATH as MCP_PATH
from harness_api.mcp_keys import McpKeys
from harness_api.mcp_server import serving
from harness_api.metrics import MetricsMiddleware, RequestMetrics
from harness_api.notify import routes as notify_routes
from harness_api.proxy import TrustedProxy
from harness_api.runtime import settle
from harness_api.services import Overrides, build_services
from harness_api.settings import Settings
from harness_api.telemetry import configure_logging, configure_tracing
from harness_api.web import WebApp

log = structlog.get_logger("harness_api")


def create_app(settings: Settings, overrides: Overrides | None = None) -> FastAPI:
    configure_logging(settings.log_level, settings.secret_values(), "api")
    configure_tracing("api", settings.otel_exporter_otlp_endpoint)
    access = Access(settings)

    async def check(scope: Scope, headers: Headers) -> Caller:
        # The MCP address opens with a person's own key and nothing else, never with a cookie.
        if route_path(scope) == MCP_PATH:
            keys: McpKeys = app.state.services.mcp_keys
            return await keys.caller_of(headers, client_key(scope))
        return await access.check(scope, headers, app.state.services.logins)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        services = await build_services(settings, overrides or Overrides())
        app.state.services = services
        metrics.registry.register(services.worldmonitor.unknown_categories)
        if services.alerts is not None:
            metrics.registry.register(services.alerts.service.metrics.registry)
        if settings.research_in_api:
            stop = asyncio.Event()  # never set: closing cancels the task, and its runs resume
            worker = asyncio.create_task(services.research.service.work(stop))
            services.background.add(worker)
        if not access.configured:
            log.warning(
                "no_login",
                detail="Anyone who can reach this port can use the API."
                if settings.allow_open_api
                else "No password or token is set. Until there is a user, only this machine can "
                "use the API. Set HARNESS_PASSWORD or HARNESS_API_TOKEN, or ALLOW_OPEN_API=true.",
            )
        log.info(
            "started",
            market=services.provider.name,
            chat="gemini" if services.chat_model_name else "commands",
        )
        assistants = await serving(services.mcp)
        settle()
        try:
            yield
        finally:
            gc.unfreeze()
            await assistants.close()
            await services.close()

    app = FastAPI(
        title="Trading harness API",
        version="0.1.0",
        description="Research, paper trading and chat over Indian market data. No live trading.",
        lifespan=lifespan,
        # Under /api, so it needs a login. The docs page needs scripts from other sites.
        openapi_url="/api/openapi.json",
        docs_url=None,
        redoc_url=None,
    )
    app.state.access = access
    metrics = RequestMetrics()
    # The last one added runs first: the proxy, metrics, CORS, the request layer and gzip.
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)
    app.add_middleware(
        RequestMiddleware,
        check=check,
        max_body_bytes=settings.max_body_bytes,
        max_file_bytes=settings.chat_file_max_bytes,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", IDLE_HEADER],
        expose_headers=["Server-Timing", "X-Request-ID"],
    )
    app.add_middleware(MetricsMiddleware, metrics=metrics)
    if settings.trusted_proxy is not None:
        app.add_middleware(TrustedProxy, host=settings.trusted_proxy)

    # No token: Prometheus reads this inside the Docker network, and nginx hides it outside.
    @app.get("/metrics", include_in_schema=False)
    async def read_metrics() -> Response:
        return Response(metrics.render(), media_type=CONTENT_TYPE_LATEST)

    install_error_handlers(app)
    app.include_router(routes.health)
    app.include_router(account_routes.api)
    app.include_router(company_routes.api)
    app.include_router(billing_routes.api)
    app.include_router(platform_routes.api)
    app.include_router(alert_target_routes.api)
    app.include_router(notify_routes.api)
    app.include_router(routes.api)
    app.include_router(data_routes.api)
    app.include_router(listing_routes.api)
    app.include_router(ai_routes.api)
    app.include_router(platform_health_routes.api)
    app.include_router(integration_routes.api)
    app.include_router(integration_routes.added_routes())
    app.include_router(broker_routes.api)
    app.include_router(goal_routes.api)
    app.include_router(lead_routes.api)
    app.include_router(idea_routes.api)
    app.include_router(lead_message_routes.api)
    app.include_router(assistant_routes.api)
    app.include_router(trust_routes.api)
    if settings.web_dist_dir is not None:
        app.router.default = WebApp(settings.web_dist_dir)
    return app
