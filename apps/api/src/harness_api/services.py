"""Builds every long-lived object once, at startup, and closes them at shutdown."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine, Mapping
from dataclasses import dataclass, field
from functools import partial
from typing import Any

import httpx
import structlog
from harness.connectors import MarketConnector
from harness.market import MarketDataProvider, market_overview
from harness.paper import Clock, utc_now
from harness.tools import ToolError, ToolRegistry
from harness_analysis import AnalysisConnector, AnalysisService, QuoteConnector, ScanBoard
from harness_market import AnnouncementsConnector, AnnouncementStore
from harness_research import Research, build_research
from langchain_core.language_models import BaseChatModel
from pydantic import SecretStr
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from harness_api.ai.ledger import Ledger, Prices, RunPurse
from harness_api.ai.research import ResearchPolicy
from harness_api.ai.tracing import keep_in_house
from harness_api.alerts import Alerts, open_alerts
from harness_api.audit import Audit
from harness_api.auth import Logins
from harness_api.auth.account import OwnAccount
from harness_api.backtest_runs import BacktestRuns, backtest_tools
from harness_api.backtests import BacktestPool, PooledResearchConnector, ProviderFactory
from harness_api.bus import RedisBus
from harness_api.cache import Cache, ComputedCache, MemoryCache, RedisCache
from harness_api.chat.agent import Agent
from harness_api.chat.forecast_tool import ForecastConnector
from harness_api.chat.gate import names_of
from harness_api.chat.proposals import ProposalConnector
from harness_api.chat.service import ChatService
from harness_api.chat.status_tool import ServiceStatusConnector
from harness_api.context import Caller, caller, set_caller
from harness_api.core.commands import CoreClient
from harness_api.core.india import indian_rules
from harness_api.core.paper import CorePaperService
from harness_api.core.relay import OutboxRelay
from harness_api.db import Sessions, create_engine, create_sessions, is_database_down, migrate
from harness_api.forecast_reader import ForecastReader
from harness_api.http import dumps
from harness_api.integrations.parts import Connectors
from harness_api.integrations.switches import Switches
from harness_api.limits import RateLimits
from harness_api.live import build_analysis, live_prices
from harness_api.paper import PaperService, StoredPaperConnector
from harness_api.preferences import LayoutStore, WatchlistStore
from harness_api.prices import price_provider
from harness_api.quotes import LivePrices
from harness_api.runner import ToolRunner
from harness_api.settings import Settings
from harness_api.store import BacktestStore, ConversationStore
from harness_api.telemetry import trace_id, traced
from harness_api.worker.queue import JobQueue
from harness_api.world_events import EventStore
from harness_api.worldmonitor.connector import WorldMonitorConnector

log = structlog.get_logger("harness_api.services")

_RETRY_SECONDS = 5.0


@dataclass(slots=True)
class Overrides:
    """Stand-ins for outside services, used by tests."""

    provider: MarketDataProvider | None = None
    provider_factory: ProviderFactory | None = None  # the same provider, for backtest workers
    clock: Clock = utc_now
    warm_up: bool = True
    chat_model: BaseChatModel | None = None
    # In place of the network, by the id of an integration.
    transports: Mapping[str, httpx.AsyncBaseTransport] = field(default_factory=dict)
    core_transport: httpx.AsyncBaseTransport | None = None


@dataclass(slots=True)
class Services:
    settings: Settings
    overrides: Overrides
    integrations: Switches
    engine: AsyncEngine
    sessions: Sessions
    audit: Audit
    logins: Logins
    account: OwnAccount
    limits: RateLimits
    relay: OutboxRelay | None
    pool: BacktestPool
    cache: Cache
    market_cache: ComputedCache
    provider: MarketDataProvider
    provider_factory: ProviderFactory  # the same prices, for work in another process
    analysis: AnalysisService
    scan: ScanBoard
    alerts: Alerts | None
    live: LivePrices | None
    forecasts: ForecastReader
    registry: ToolRegistry
    runner: ToolRunner
    announcements: AnnouncementStore
    worldmonitor: WorldMonitorConnector
    world_events: EventStore
    paper: PaperService
    backtests: BacktestRuns
    conversations: ConversationStore
    layouts: LayoutStore
    watchlists: WatchlistStore
    chat: ChatService
    model: BaseChatModel | None
    ledger: Ledger
    research: Research
    background: set[asyncio.Task[None]] = field(default_factory=set)

    def overview_json(self) -> bytes:
        return dumps(market_overview(self.provider))

    @property
    def chat_model_name(self) -> str | None:
        """None while the chat takes commands only."""
        on = self.model is not None and self.integrations.is_on("ai_chat")
        return self.settings.gemini_model if on else None

    async def close(self) -> None:
        for task in self.background:
            task.cancel()
        await asyncio.gather(*self.background, return_exceptions=True)
        if self.alerts is not None:
            await self.alerts.close()
        await self.scan.close()
        await self.pool.close()
        if self.relay is not None:
            await self.relay.close()
        await self.integrations.close()
        await self.worldmonitor.close()
        await self.paper.close()
        await self.cache.close()
        await self.engine.dispose()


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


async def build_services(
    settings: Settings, overrides: Overrides, *, trading: bool = True
) -> Services:
    """``trading`` is False in the worker: only the API checks the books, relays events and
    runs the alerts."""
    if overrides.chat_model is not None and settings.gemini_api_key is None:
        # The stand-in needs no key, but the switches ask for one.
        settings = settings.model_copy(update={"gemini_api_key": SecretStr("stand-in")})
    keep_in_house()
    engine = create_engine(settings.database_url.get_secret_value(), settings.database_pool_size)
    sessions = create_sessions(engine)
    audit = Audit(settings.code_version)
    cache: Cache = (
        RedisCache.from_url(settings.redis_url.get_secret_value())
        if settings.redis_url
        else MemoryCache()
    )
    limits = RateLimits(
        cache, chat=settings.chat_per_minute, backtests=settings.backtests_per_minute
    )
    prices_from = partial(price_provider, settings.market_provider, settings.market_data_dir)
    provider = overrides.provider or prices_from()
    market_cache = ComputedCache(settings.market_cache_seconds)

    integrations = Switches("api" if trading else "worker", sessions, settings)
    # Off until its switch says otherwise. The news page reads what it stored all the same.
    worldmonitor = WorldMonitorConnector(None, cache)

    relay = (
        OutboxRelay(sessions, RedisBus.from_url(settings.redis_url.get_secret_value()))
        if settings.redis_url
        else None
    )
    paper_options: dict[str, Any] = {
        "clock": overrides.clock,
        "draft_minutes": settings.draft_minutes,
        "on_commit": relay.wake if relay is not None else lambda: None,
        "rules": indian_rules(provider, settings.instruments_file),
    }
    paper = PaperService(sessions, provider, audit, **paper_options)
    if settings.core_url is not None and settings.core_secret is not None:
        core = CoreClient(
            settings.core_url,
            settings.core_secret.get_secret_value(),
            transport=overrides.core_transport,
        )
        paper = CorePaperService(sessions, provider, audit, core=core, **paper_options)
    factory = overrides.provider_factory or prices_from
    pool = BacktestPool(
        factory,
        workers=settings.backtest_workers,
        timeout=settings.backtest_timeout_seconds,
    )
    reports = BacktestStore(sessions)
    backtests = BacktestRuns(
        JobQueue(sessions),
        reports,
        pool,
        before_run=limits.backtest,
        most_waiting=settings.backtests_waiting,
    )
    registry = ToolRegistry(timeout_s=settings.chat_tool_timeout_seconds)
    # To add an outside service, write a file in integrations/catalogue. These are always on.
    registry.register(MarketConnector(provider))
    registry.register(
        PooledResearchConnector(
            provider,
            pool,
            limits.backtest,
            reports.save,
            more=backtest_tools(backtests, provider),
        )
    )
    registry.register(StoredPaperConnector(paper))
    registry.register(worldmonitor)
    registry.switch_off(worldmonitor.name)
    announcements = AnnouncementStore(clock=overrides.clock)
    registry.register(AnnouncementsConnector(announcements))
    prices = await live_prices(
        provider,
        settings.live_sample_ticks_per_second,
        settings.redis_url.get_secret_value() if settings.redis_url else None,
    )
    analysis, live, feeding = await build_analysis(provider, prices)
    registry.register(QuoteConnector(analysis))
    # Off until its switch says otherwise. ``get_quote`` above stays.
    registry.register(AnalysisConnector(analysis))
    registry.switch_off(AnalysisConnector.name)
    analysis.switch(False)
    alerts = None
    if trading:
        alerts = await asyncio.to_thread(
            open_alerts, settings.monitoring_db, provider, prices, settings.notify
        )
        registry.register(alerts.connector)
    forecasts = ForecastReader(sessions, provider)
    registry.register(ForecastConnector(forecasts))
    registry.register(ProposalConnector(provider))
    registry.register(ServiceStatusConnector(registry))

    runner = ToolRunner(registry)
    model = overrides.chat_model or await asyncio.to_thread(_gemini, settings)
    ledger = Ledger(
        sessions,
        integrations,
        Prices(settings.gemini_input_usd, settings.gemini_output_usd),
        settings.gemini_model,
    )
    policy = ResearchPolicy(integrations, ledger, lambda: caller().owner)
    research = build_research(
        engine,
        runner.run,
        chat_model=model,
        model_name=settings.gemini_model,
        live_news=lambda: integrations.is_on("worldmonitor"),
        trace_id=trace_id,
        traced=partial(traced, "research"),
        requester=lambda: caller().owner,
        rules=policy.rules,
        closed=policy.closed,
        before=policy.before if model is not None else None,
        purse=partial(RunPurse, ledger),
    )
    registry.register(research.connector)
    registry.register(research.start)
    registry.switch_off(research.start.name)
    agent = (
        Agent(
            model,
            registry.tools,
            max_steps=settings.chat_max_steps,
            max_tokens=settings.chat_max_tokens,
            result_chars=settings.chat_tool_result_chars,
            ledger=ledger,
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

    chat = ChatService(
        conversations,
        runner,
        agent,
        agent_on=lambda: integrations.is_on("ai_chat"),
        total_timeout=settings.chat_total_timeout_seconds,
        history_messages=settings.chat_history_messages,
        names=names,
    )
    logins = Logins(sessions, audit, settings)
    services = Services(
        settings=settings,
        overrides=overrides,
        integrations=integrations,
        engine=engine,
        sessions=sessions,
        audit=audit,
        logins=logins,
        account=OwnAccount(sessions, audit, logins),
        limits=limits,
        relay=relay,
        pool=pool,
        cache=cache,
        market_cache=market_cache,
        provider=provider,
        provider_factory=factory,
        analysis=analysis,
        scan=ScanBoard(analysis),
        alerts=alerts,
        live=live,
        forecasts=forecasts,
        registry=registry,
        runner=runner,
        announcements=announcements,
        worldmonitor=worldmonitor,
        world_events=EventStore(sessions, provider),
        paper=paper,
        backtests=backtests,
        conversations=conversations,
        layouts=LayoutStore(sessions),
        watchlists=WatchlistStore(sessions),
        chat=chat,
        model=model,
        ledger=ledger,
        research=research,
    )
    integrations.parts = Connectors(services)
    await _start(services, trading)
    _in_background(services, integrations.run(engine))
    if overrides.warm_up:
        _warm_up(services)
    if feeding is not None:
        _in_background(services, feeding)
    if alerts is not None:
        alerts.start()
    return services


async def _start(services: Services, trading: bool) -> None:
    """Migrate, then check the paper account's books. Nothing trades before that is done.

    If the database is down, prices are served anyway and this is tried again until it works.
    """

    async def prepare() -> None:
        set_caller(Caller())  # the app itself, whoever ran in this task before
        if services.settings.auto_migrate:
            await migrate(services.engine)
        if trading:
            await services.paper.recover()
        await services.integrations.apply()
        if trading and services.relay is not None:
            _in_background(services, services.relay.run(services.engine))

    async def keep_trying() -> None:
        while True:
            await asyncio.sleep(_RETRY_SECONDS)
            try:
                await prepare()
            except SQLAlchemyError as error:
                if not is_database_down(error):
                    log.exception("start_failed")
            except Exception:
                log.exception("start_failed")
            else:
                log.info("database_back")
                return

    try:
        await prepare()
    except SQLAlchemyError as error:
        if not is_database_down(error):
            raise
        log.error("database_down_at_start", error=type(error).__name__)
        _in_background(services, keep_trying())


def _in_background(services: Services, work: Coroutine[Any, Any, None]) -> None:
    task = asyncio.create_task(work)
    services.background.add(task)
    task.add_done_callback(services.background.discard)


def _warm_up(services: Services) -> None:
    """Fill the caches behind the first page, without holding up the start."""

    async def warm() -> None:
        try:
            await services.market_cache.get("overview", services.overview_json)
            await services.pool.warm_up()
            await services.worldmonitor.events()
        except ToolError as error:
            log.info("warm_up_skipped", reason=str(error))
        except Exception:
            log.exception("warm_up_failed")

    _in_background(services, warm())
