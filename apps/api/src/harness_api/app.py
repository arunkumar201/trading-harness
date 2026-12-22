"""Puts the app together."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from harness_api import routes
from harness_api.http import RequestMiddleware, install_error_handlers
from harness_api.logs import configure_logging
from harness_api.services import Overrides, build_services
from harness_api.settings import Settings

log = structlog.get_logger("harness_api")


def create_app(settings: Settings, overrides: Overrides | None = None) -> FastAPI:
    configure_logging(settings.log_level, settings.secret_values())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        services = await build_services(settings, overrides or Overrides())
        app.state.services = services
        if settings.harness_api_token is None:
            log.warning("no_api_token", detail="Anyone who can reach this port can use the API.")
        log.info(
            "started",
            market=services.provider.name,
            chat="gemini" if services.chat_model_name else "commands",
        )
        try:
            yield
        finally:
            await services.close()

    app = FastAPI(
        title="Trading harness API",
        version="0.1.0",
        description="Research, paper trading and chat over Indian market data. No live trading.",
        lifespan=lifespan,
    )
    token = settings.harness_api_token
    # The last one added runs first: CORS, then the request layer, then gzip.
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)
    app.add_middleware(
        RequestMiddleware,
        token=token.get_secret_value() if token else None,
        max_body_bytes=settings.max_body_bytes,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["Server-Timing", "X-Request-ID"],
    )
    install_error_handlers(app)
    app.include_router(routes.health)
    app.include_router(routes.api)
    return app
