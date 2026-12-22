"""Builds every long-lived object once, at startup, and closes them at shutdown."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field

import httpx
import structlog
from harness.connectors import MarketConnector, ResearchConnector
from harness.market import (
    BhavcopyProvider,
    MarketDataProvider,
    SyntheticProvider,
    market_overview,
)
from harness.research import BacktestReport
from harness.tools import ToolError, ToolRegistry
from langchain_core.language_models import BaseChatModel
from sqlalchemy.ext.asyncio import AsyncEngine

from harness_api.cache import Cache, ComputedCache, MemoryCache, RedisCache
from harness_api.chat.agent import Agent
from harness_api.chat.gate import names_of
from harness_api.chat.service import ChatService
from harness_api.db import create_engine, create_sessions, migrate
from harness_api.http import dumps
from harness_api.paper import PaperService, StoredPaperConnector
from harness_api.runner import ToolRunner
from harness_api.settings import Settings
from harness_api.store import BacktestStore, ConversationStore
from harness_api.worldmonitor.client import McpClient
from harness_api.worldmonitor.connector import WorldMonitorConnector

log = structlog.get_logger("harness_api.services")


@dataclass(slots=True)
class Overrides:
    """Stand-ins for outside services, used by tests."""

    provider: MarketDataProvider | None = None
    chat_model: BaseChatModel | None = None
    worldmonitor_transport: httpx.AsyncBaseTransport | None = None


@dataclass(slots=True)
class Services:
    settings: Settings
    engine: AsyncEngine
    cache: Cache
    market_cache: ComputedCache
    provider: MarketDataProvider
    registry: ToolRegistry
    runner: ToolRunner
    worldmonitor: WorldMonitorConnector
    paper: PaperService
    backtests: BacktestStore
    conversations: ConversationStore
    chat: ChatService
    chat_model_name: str | None
    background: set[asyncio.Task[None]] = field(default_factory=set)

    def overview_json(self) -> bytes:
        return dumps(market_overview(self.provider))

    async def close(self) -> None:
        for task in self.background:
            task.cancel()
        await asyncio.gather(*self.background, return_exceptions=True)
        await self.worldmonitor.close()
        await self.cache.close()
        await self.engine.dispose()


def _provider(settings: Settings) -> MarketDataProvider:
    return BhavcopyProvider() if settings.market_provider == "bhavcopy" else SyntheticProvider()


def _gemini(settings: Settings) -> BaseChatModel | None:
    if settings.gemini_api_key is None:
        return None
    # Imported late: the Google client takes about a second to load and may not be needed.
    from langchain_google_genai import ChatGoogleGenerativeAI

    return ChatGoogleGenerativeAI(
        model=settings.gemini_model,
        api_key=settings.gemini_api_key,
        timeout=60,
        max_retries=2,
    )


async def build_services(settings: Settings, overrides: Overrides) -> Services:
    engine = create_engine(settings.database_url.get_secret_value(), settings.database_pool_size)
    if settings.auto_migrate:
        await migrate(engine)
    sessions = create_sessions(engine)
    cache: Cache = (
        RedisCache.from_url(settings.redis_url.get_secret_value())
        if settings.redis_url
        else MemoryCache()
    )
    provider = overrides.provider or _provider(settings)
    market_cache = ComputedCache(settings.market_cache_seconds)

    client = None
    if settings.worldmonitor_url:
        key = settings.worldmonitor_api_key
        client = McpClient(
            settings.worldmonitor_url,
            key.get_secret_value() if key else None,
            timeout=settings.worldmonitor_timeout_seconds,
            transport=overrides.worldmonitor_transport,
        )
    worldmonitor = WorldMonitorConnector(
        client,
        cache,
        ttl=settings.worldmonitor_cache_seconds,
        page_wait=settings.worldmonitor_page_wait_seconds,
    )

    paper = PaperService(sessions, provider)
    backtests = BacktestStore(sessions)

    async def save_run(report: BacktestReport) -> str:
        return str((await backtests.save(report))["id"])

    registry = ToolRegistry()
    # To add a service, write its connector and register it here. Nothing else changes.
    registry.register(MarketConnector(provider))
    registry.register(ResearchConnector(provider, on_run=save_run))
    registry.register(StoredPaperConnector(paper))
    registry.register(worldmonitor)

    runner = ToolRunner(registry, settings.chat_tool_timeout_seconds)
    model = overrides.chat_model or await asyncio.to_thread(_gemini, settings)
    agent = (
        Agent(
            model,
            registry.tools(),
            max_steps=settings.chat_max_steps,
            result_chars=settings.chat_tool_result_chars,
        )
        if model is not None
        else None
    )
    conversations = ConversationStore(sessions)

    async def names() -> Mapping[str, str]:
        try:
            return names_of(await asyncio.to_thread(provider.instruments))
        except ToolError:  # no prices loaded yet; the order itself will say so
            return {}

    async def open_orders() -> Mapping[str, str]:
        try:
            snapshot = await paper.snapshot()
        except ToolError:
            return {}
        return {order.id: order.symbol for order in snapshot.orders if order.status == "OPEN"}

    chat = ChatService(
        conversations,
        runner,
        agent,
        total_timeout=settings.chat_total_timeout_seconds,
        history_messages=settings.chat_history_messages,
        names=names,
        open_orders=open_orders,
    )
    services = Services(
        settings=settings,
        engine=engine,
        cache=cache,
        market_cache=market_cache,
        provider=provider,
        registry=registry,
        runner=runner,
        worldmonitor=worldmonitor,
        paper=paper,
        backtests=backtests,
        conversations=conversations,
        chat=chat,
        chat_model_name=settings.gemini_model if model is not None else None,
    )
    _warm_up(services)
    return services


def _warm_up(services: Services) -> None:
    """Fill the caches behind the first page, without holding up the start."""

    async def warm() -> None:
        try:
            await services.market_cache.get("overview", services.overview_json)
            await services.worldmonitor.events()
        except ToolError as error:
            log.info("warm_up_skipped", reason=str(error))
        except Exception:
            log.exception("warm_up_failed")

    task = asyncio.create_task(warm())
    services.background.add(task)
    task.add_done_callback(services.background.discard)
