"""Builds every long-lived object once, at startup, and closes them at shutdown."""

from __future__ import annotations

import asyncio
import signal
from collections.abc import Callable, Coroutine, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from functools import partial
from typing import Any

import httpx
import structlog
from harness.brokers import Broker, all_brokers, real_connectors
from harness.brokers.trading import Trader
from harness.brokers.wire import new_client
from harness.connectors import MarketConnector
from harness.market import MarketDataProvider, listings, market_overview
from harness.paper import Clock, utc_now
from harness.tools import Tool, ToolError, ToolRegistry
from harness_analysis import AnalysisConnector, AnalysisService, QuoteConnector, ScanBoard
from harness_market import AnnouncementsConnector, AnnouncementStore
from harness_monitoring.notify.email import SmtpSend, smtp_send
from harness_monitoring.notify.settings import NotifySettings
from harness_research import Isolation, Research, build_research
from harness_research.india import NSE_LARGE_CAPS
from langchain_core.language_models import BaseChatModel
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from pydantic import SecretStr
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from harness_api.ai.ledger import Ledger, Prices, paid_by
from harness_api.ai.research import ResearchPolicy, feature_of
from harness_api.ai.tracing import keep_in_house
from harness_api.alert_events import AlertEvents
from harness_api.alert_targets import AlertTargets
from harness_api.alerts import Alerts, AlertsByOrganisation, file_of, open_alerts
from harness_api.assistant_memory import AssistantMemory
from harness_api.assistant_settings import AssistantSettingsStore
from harness_api.assistant_skills import LOAD_SKILL, AssistantSkills
from harness_api.audit import Audit
from harness_api.auth import Device, Logins, Notice
from harness_api.auth.account import OwnAccount
from harness_api.auth.company import CompanyLogin
from harness_api.auth.invitations import Invitations
from harness_api.backtest_runs import BacktestRuns, backtest_tools
from harness_api.backtests import BacktestPool, PooledResearchConnector, ProviderFactory
from harness_api.billing import Billing, Meter, SampleBilling
from harness_api.billing.ai import AiMeter
from harness_api.billing.alerts import MeteredAlerts
from harness_api.broker_connections import BrokerConnections, BrokerTools
from harness_api.broker_orders import BrokerOrders
from harness_api.bus import RedisBus
from harness_api.cache import Cache, ComputedCache, MemoryCache, RedisCache
from harness_api.chat.agent import Agent
from harness_api.chat.attachments import AttachmentStore, FileLimits
from harness_api.chat.forecast_tool import ForecastConnector
from harness_api.chat.gate import names_of
from harness_api.chat.leads_tool import LeadConnector
from harness_api.chat.proposals import ProposalConnector
from harness_api.chat.screen_tool import ScreenConnector
from harness_api.chat.service import ChatService
from harness_api.chat.status_tool import ServiceStatusConnector
from harness_api.context import FIRST_ORGANISATION, Caller, acting_as, caller, set_caller
from harness_api.core.commands import CoreClient
from harness_api.core.india import indian_rules
from harness_api.core.paper import CorePaperService, ReadPaperService
from harness_api.core.relay import OutboxRelay
from harness_api.data_export import DataExport
from harness_api.db import (
    Sessions,
    UserRow,
    create_engine,
    create_sessions,
    is_database_down,
    migrate,
)
from harness_api.forecast_reader import ForecastReader
from harness_api.forecast_watch import ForecastWatch
from harness_api.goal_runs import RULES, GoalRuns, GoalTools
from harness_api.goals import Goals
from harness_api.guide import Guide
from harness_api.http import dumps
from harness_api.ideas import IdeaStore
from harness_api.integrations.broker import SWITCH_OF
from harness_api.integrations.parts import Connectors
from harness_api.integrations.switches import Switches
from harness_api.intraday import fill_orders, sample_trades
from harness_api.lead_messages import LeadMessages
from harness_api.lead_tests import LeadTests
from harness_api.leads import LeadStore
from harness_api.limits import RateLimits
from harness_api.live import build_analysis, live_prices, real_source_set_up
from harness_api.mail import Mail
from harness_api.mcp_keys import McpKeys
from harness_api.mcp_server import mcp_sessions
from harness_api.organisations import NotKeptApart, Organisations
from harness_api.outbound import PublicWeb
from harness_api.paper import PaperAccounts, PaperService, StoredPaperConnector
from harness_api.preferences import LayoutStore, WatchlistStore, WorkspaceStore
from harness_api.prices import price_provider
from harness_api.quotes import LivePrices
from harness_api.readiness import OtherAccounts
from harness_api.runner import ToolRunner
from harness_api.settings import Settings
from harness_api.store import BacktestStore, ConversationStore
from harness_api.telemetry import trace_id, traced
from harness_api.tenancy import across, current_organisation, enter
from harness_api.timeline import StockTimeline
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
    # In place of the network, by the id of an integration. All brokers share "brokers".
    transports: Mapping[str, httpx.AsyncBaseTransport] = field(default_factory=dict)
    company_transport: httpx.AsyncBaseTransport | None = None  # the internet, for company sign-in
    # The real and demo brokers: what reads, and apart from it what sends orders.
    connectors: Callable[[httpx.AsyncClient, Clock], tuple[list[Broker], list[Trader]]] = (
        real_connectors
    )
    send_mail: SmtpSend = smtp_send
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
    organisations: Organisations
    invitations: Invitations
    mail: Mail
    company: CompanyLogin
    web: PublicWeb
    billing: Billing
    limits: RateLimits
    relay: OutboxRelay | None
    pool: BacktestPool
    cache: Cache
    market_cache: ComputedCache
    provider: MarketDataProvider
    provider_factory: ProviderFactory  # the same prices, for work in another process
    analysis: AnalysisService
    scan: ScanBoard
    alerts_by_organisation: AlertsByOrganisation | None
    alert_targets: AlertTargets
    live: LivePrices | None
    forecasts: ForecastReader
    registry: ToolRegistry
    runner: ToolRunner
    brokers: BrokerConnections
    broker_orders: BrokerOrders
    broker_client: httpx.AsyncClient
    goals: Goals
    leads: LeadStore
    ideas: IdeaStore
    lead_tests: LeadTests
    lead_messages: LeadMessages
    goal_runs: GoalRuns
    mcp_keys: McpKeys
    mcp: StreamableHTTPSessionManager
    announcements: AnnouncementStore
    worldmonitor: WorldMonitorConnector
    world_events: EventStore
    papers: PaperAccounts
    other_accounts: OtherAccounts
    backtests: BacktestRuns
    conversations: ConversationStore
    layouts: LayoutStore
    watchlists: WatchlistStore
    workspaces: WorkspaceStore
    assistant_settings: AssistantSettingsStore
    assistant_skills: AssistantSkills
    assistant_memory: AssistantMemory
    guide: Guide
    exports: DataExport
    chat: ChatService
    model: BaseChatModel | None
    ledger: Ledger
    research: Research
    background: set[asyncio.Task[None]] = field(default_factory=set)

    @property
    def paper(self) -> PaperService:
        """The paper account of the caller's organisation."""
        return self.papers.ours()

    @property
    def alerts(self) -> Alerts | None:
        """Those of the first organisation, whose service also counts for the metrics."""
        every = self.alerts_by_organisation
        return None if every is None else every.first

    async def tell_old_address(self, email: str, name: str) -> None:
        """So that nobody loses their account to another address without a word."""
        organisation = await self.organisations.by_id(current_organisation())
        if organisation is not None and self.mail.on:
            self.mail.later(self.mail.address_changed(email, name, organisation.name))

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
        if self.alerts_by_organisation is not None:
            await self.alerts_by_organisation.close()
        await self.scan.close()
        await self.pool.close()
        if self.relay is not None:
            await self.relay.close()
        await self.broker_orders.close()
        await self.broker_client.aclose()
        await self.integrations.close()
        await self.worldmonitor.close()
        await self.mail.close()
        await self.web.close()
        await self.papers.close()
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
        max_output_tokens=settings.chat_max_output_tokens,
    )


class _ResearchIsolation(Isolation):
    """Tells the research package whose runs a call is about."""

    def organisation(self) -> str:
        return current_organisation()

    async def enter(self, connection: AsyncConnection) -> None:
        await enter(connection)

    def everyone(self) -> AbstractContextManager[None]:
        return across("research")

    def within(self, organisation: str) -> AbstractContextManager[None]:
        return acting_as(Caller(organisation_id=organisation))


async def build_services(
    settings: Settings, overrides: Overrides, *, trading: bool = True
) -> Services:
    """``trading`` is False in the worker: only the API checks the books, relays events and
    runs the alerts. The worker reads the paper account and never writes it."""
    if overrides.chat_model is not None and settings.gemini_api_key is None:
        # The stand-in needs no key, but the switches ask for one.
        settings = settings.model_copy(update={"gemini_api_key": SecretStr("stand-in")})
    keep_in_house()
    engine = create_engine(settings.database_url.get_secret_value(), settings.database_pool_size)
    sessions = create_sessions(engine)
    audit = Audit(settings.code_version)
    organisations = Organisations(sessions, audit, allow_more=settings.more_organisations)
    billing = Billing(
        sessions,
        audit,
        SampleBilling() if settings.billing_provider == "sample" else None,
        overrides.clock,
    )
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
    prices = await live_prices(
        provider,
        settings.live_sample_ticks_per_second,
        settings.redis_url.get_secret_value() if settings.redis_url else None,
        real_source=real_source_set_up(settings),
    )
    trades = sample_trades(provider, settings, prices, overrides.clock)
    paper_options: dict[str, Any] = {
        "trades": trades,
        "clock": overrides.clock,
        "draft_minutes": settings.draft_minutes,
        "on_commit": relay.wake if relay is not None else lambda: None,
        "rules": indian_rules(provider, settings.instruments_file),
    }
    core = None
    if settings.core_url is not None and settings.core_secret is not None:
        core = CoreClient(
            settings.core_url,
            settings.core_secret.get_secret_value(),
            transport=overrides.core_transport,
        )

    def open_account(organisation: str, *, check_on_use: bool = True) -> PaperService:
        options = {**paper_options, "organisation": organisation, "check_on_use": check_on_use}
        if not trading:
            return ReadPaperService(sessions, provider, audit, **options)
        if core is not None:
            return CorePaperService(sessions, provider, audit, core=core, **options)
        return PaperService(sessions, provider, audit, **options)

    # Where there is trading, the first one is checked at the start, before anything is served.
    papers = PaperAccounts(open_account(FIRST_ORGANISATION, check_on_use=not trading), open_account)
    factory = overrides.provider_factory or prices_from
    pool = BacktestPool(
        factory,
        workers=settings.backtest_workers,
        timeout=settings.backtest_timeout_seconds,
    )
    reports = BacktestStore(sessions)
    backtests = BacktestRuns(
        JobQueue.ours(sessions),
        reports,
        pool,
        before_run=limits.backtest,
        most_waiting=settings.backtests_waiting,
        use=partial(billing.use, Meter.BACKTESTS),
    )
    registry = ToolRegistry(timeout_s=settings.chat_tool_timeout_seconds)
    # To add an outside service, write a file in integrations/catalogue. These are always on.
    known_sectors = {symbol: sector for symbol, (sector, _) in NSE_LARGE_CAPS.items() if sector}
    registry.register(MarketConnector(provider, known_sectors))
    registry.register(
        PooledResearchConnector(
            provider,
            pool,
            limits.backtest,
            reports.save,
            more=backtest_tools(backtests, provider),
            use=partial(billing.use, Meter.BACKTESTS),
        )
    )
    registry.register(StoredPaperConnector(papers.ours, provider))
    registry.register(worldmonitor)
    registry.switch_off(worldmonitor.name)
    announcements = AnnouncementStore(clock=overrides.clock, samples=provider.synthetic)
    registry.register(AnnouncementsConnector(announcements))
    analysis, live, feeding = await build_analysis(provider, prices)
    registry.register(QuoteConnector(analysis))
    world_events = EventStore(sessions, provider)
    registry.register(
        StockTimeline(
            provider, announcements, worldmonitor, world_events, live=live, clock=overrides.clock
        )
    )
    # Off until its switch says otherwise. ``get_quote`` above stays.
    registry.register(AnalysisConnector(analysis))
    registry.switch_off(AnalysisConnector.name)
    analysis.switch(False)
    alert_targets = AlertTargets(
        sessions, audit, settings.alert_targets_secret, settings.alert_mail
    )
    alerts = None
    if trading:

        def alerts_of(organisation: str) -> Alerts:
            file = file_of(settings.monitoring_db, organisation)
            first = organisation == FIRST_ORGANISATION
            notify = settings.notify if first else NotifySettings()
            return open_alerts(file, provider, prices, notify)

        alerts = AlertsByOrganisation(
            await asyncio.to_thread(alerts_of, FIRST_ORGANISATION),
            alerts_of,
            organisations.active,
            alert_targets,
        )
        registry.register(MeteredAlerts(alerts, billing))
        billing.active_alerts = alerts.active
    forecasts = ForecastReader(sessions, provider)
    registry.register(ForecastConnector(forecasts))
    registry.register(ProposalConnector(provider))
    registry.register(ScreenConnector(provider))
    leads = LeadStore(sessions)
    registry.register(LeadConnector(leads, provider, overrides.clock))
    broker_client = new_client(overrides.transports.get("brokers"))
    real, traders = overrides.connectors(broker_client, overrides.clock)
    demo_only = settings.broker_orders == "demo"
    brokers = BrokerConnections(
        sessions,
        audit,
        [*all_brokers(provider, overrides.clock), *real],
        settings.broker_tokens_secret,
        switched_on=lambda broker: broker in SWITCH_OF and integrations.is_on(SWITCH_OF[broker]),
        can_order=frozenset(
            trader.id
            for trader in traders
            if settings.broker_orders != "off" and (trader.demo or not demo_only)
        ),
        clock=overrides.clock,
    )
    # Only this gets what can send an order. A worker has nobody at the screen, so it gets none.
    broker_orders = BrokerOrders(
        sessions,
        audit,
        brokers,
        traders if trading else (),
        papers.ours,
        settings,
        clock=overrides.clock,
    )
    registry.register(BrokerTools(brokers))
    assistant_skills = AssistantSkills(sessions, audit)
    registry.register(assistant_skills)
    registry.register(ServiceStatusConnector(registry))

    runner = ToolRunner(registry)
    model = overrides.chat_model or await asyncio.to_thread(_gemini, settings)
    prices_of_ai = Prices.of(settings.ai_input_usd_per_million, settings.ai_output_usd_per_million)
    ledger = Ledger(sessions, integrations, prices_of_ai, settings.gemini_model)
    if model is not None:
        # The one count of what the AI costs. It hangs on the model, so no call goes past it.
        AiMeter(
            billing,
            input_usd=settings.ai_input_usd_per_million,
            output_usd=settings.ai_output_usd_per_million,
            most_output=settings.chat_max_output_tokens,
            ledger=ledger,
        ).watch(model)
    policy = ResearchPolicy(integrations, ledger, billing, lambda: caller().owner)
    research = build_research(
        engine,
        runner.run,
        chat_model=model,
        model_name=settings.gemini_model,
        live_news=lambda: integrations.is_on("worldmonitor") and not worldmonitor.on_sample,
        sample_news=provider.synthetic,
        trace_id=trace_id,
        traced=partial(traced, "research"),
        requester=lambda: caller().owner,
        rules=policy.rules,
        closed=policy.closed,
        before=policy.before if model is not None else None,
        paid_by=lambda run: paid_by(feature_of(run.request.depth), run.requested_by),
        isolation=_ResearchIsolation(),
        use=partial(billing.use, Meter.RESEARCH_RUNS),
    )
    registry.register(research.connector)
    registry.register(research.start)
    registry.switch_off(research.start.name)
    agent_options: dict[str, Any] = {
        "max_steps": settings.chat_max_steps,
        "max_tokens": settings.chat_max_tokens,
        "result_chars": settings.chat_tool_result_chars,
    }

    # load_skill is only for someone who has a skill: ``own_agent`` adds it then.
    def usual() -> list[Tool]:
        return [tool for tool in registry.tools() if tool.name != LOAD_SKILL]

    agent = Agent(model, usual, **agent_options) if model is not None else None
    goal_tools = GoalTools(registry)
    conversations = ConversationStore(sessions)

    async def names() -> Mapping[str, str]:
        try:
            return names_of(await asyncio.to_thread(listings, provider))
        except ToolError:  # no prices loaded yet; the order itself will say so
            return {}

    assistant_settings = AssistantSettingsStore(
        sessions,
        audit,
        most_steps=settings.chat_max_steps,
        most_tokens=settings.chat_max_tokens,
        model=settings.gemini_model if model is not None else None,
        tools=registry.tools,
    )

    assistant_memory = AssistantMemory(sessions, audit)

    async def tools_off() -> frozenset[str]:
        return await assistant_settings.tools_off(caller().user)

    async def own_agent(off: frozenset[str]) -> Agent | None:
        """The person's own, with their instructions, lower limits, tools, skills and facts."""
        if model is None:
            return None
        own = await assistant_settings.tailored(caller().user)
        skills = "" if LOAD_SKILL in off else await assistant_skills.index(caller().user)
        facts = await assistant_memory.rules(caller().user)
        if own is None and not off and not skills and not facts:
            return agent
        steps, tokens, rules = own or (settings.chat_max_steps, settings.chat_max_tokens, "")
        rules += facts + skills
        hidden = off if skills else off | {LOAD_SKILL}
        options = {**agent_options, "max_steps": steps, "max_tokens": tokens}
        return Agent(
            model,
            lambda: [tool for tool in registry.tools() if tool.name not in hidden],
            **options,
            more_rules=rules,
        )

    async def goal_agent(off: frozenset[str]) -> Agent:
        """With the goal owner's instructions and facts. The rules of a goal come last and win."""
        assert model is not None  # noqa: S101 - only offered with a model, below
        user = caller().user
        own = await assistant_settings.tailored(user)
        words = (own[2] if own else "") + await assistant_memory.rules(user)
        return Agent(
            model,
            lambda: [tool for tool in goal_tools.tools() if tool.name not in off],
            **agent_options,
            more_rules=words + RULES,
        )

    attachments = AttachmentStore(
        sessions,
        FileLimits(
            file_bytes=settings.chat_file_max_bytes,
            text_bytes=settings.chat_text_file_max_bytes,
            message_files=settings.chat_message_max_files,
            message_bytes=settings.chat_message_files_bytes,
            person_bytes=settings.chat_person_files_bytes,
        ),
    )
    chat = ChatService(
        conversations,
        runner,
        agent,
        agent_on=lambda: integrations.is_on("ai_chat"),
        own_agent=own_agent,
        tools_off=tools_off,
        total_timeout=settings.chat_total_timeout_seconds,
        history_messages=settings.chat_history_messages,
        names=names,
        files=attachments,
    )
    logins = Logins(sessions, audit, settings, billing.check_seats)
    mail, web = Mail(settings, overrides.send_mail), PublicWeb(overrides.company_transport)
    if mail.on:
        logins.on_new_device = _sign_in_notice(mail, organisations)
    services = Services(
        settings=settings,
        overrides=overrides,
        integrations=integrations,
        engine=engine,
        sessions=sessions,
        audit=audit,
        logins=logins,
        account=OwnAccount(sessions, audit, logins),
        organisations=organisations,
        invitations=Invitations(
            sessions, audit, logins, mail, partial(billing.check_seats, more=1)
        ),
        mail=mail,
        company=CompanyLogin(sessions, audit, logins, settings, web),
        web=web,
        billing=billing,
        limits=limits,
        relay=relay,
        pool=pool,
        cache=cache,
        market_cache=market_cache,
        provider=provider,
        provider_factory=factory,
        analysis=analysis,
        scan=ScanBoard(analysis),
        alerts_by_organisation=alerts,
        alert_targets=alert_targets,
        live=live,
        forecasts=forecasts,
        registry=registry,
        runner=runner,
        brokers=brokers,
        broker_orders=broker_orders,
        broker_client=broker_client,
        goals=Goals(sessions, audit, clock=overrides.clock),
        leads=leads,
        ideas=IdeaStore(sessions),
        lead_tests=LeadTests(
            JobQueue(sessions),
            provider,
            announcements,
            before_run=limits.backtest,
            code_version=settings.code_version,
        ),
        lead_messages=LeadMessages(
            sessions,
            audit,
            logins,
            leads,
            mail,
            synthetic=provider.synthetic,
            app_url=settings.public_url,
            clock=overrides.clock,
        ),
        goal_runs=GoalRuns(
            sessions,
            audit,
            billing,
            goal_tools,
            goal_agent if model is not None else None,
            tools_off=tools_off,
            seconds=settings.chat_total_timeout_seconds,
            needs_two_step=logins.needs_two_step,
            owner_allowed=logins.owner_still_signs_in,
            clock=overrides.clock,
        ),
        mcp_keys=McpKeys(sessions, audit, logins, clock=overrides.clock),
        mcp=mcp_sessions(runner, limits, result_chars=settings.chat_tool_result_chars),
        announcements=announcements,
        worldmonitor=worldmonitor,
        world_events=world_events,
        papers=papers,
        other_accounts=OtherAccounts(papers, organisations),
        backtests=backtests,
        conversations=conversations,
        layouts=LayoutStore(sessions),
        watchlists=WatchlistStore(sessions),
        workspaces=WorkspaceStore(sessions),
        assistant_settings=assistant_settings,
        assistant_skills=assistant_skills,
        assistant_memory=assistant_memory,
        guide=Guide(sessions, real_prices=not provider.synthetic, ai_model=model is not None),
        exports=DataExport(sessions, audit, runner),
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
    if trading and core is None and trades is not None:
        _in_background(services, fill_orders(papers.opened))
    if alerts is not None:
        await alerts.start()
        watch = ForecastWatch(sessions, alerts, synthetic=provider.synthetic)
        _in_background(services, watch.run())
        events = AlertEvents(
            alerts,
            sessions,
            announcements=announcements,
            papers=papers,
            synthetic=provider.synthetic,
            clock=overrides.clock,
        )
        _in_background(services, events.run())
    if trading and mail.on:
        _in_background(services, services.lead_messages.run())
    return services


def _sign_in_notice(mail: Mail, organisations: Organisations) -> Notice:
    def notice(user: UserRow, device: Device) -> None:
        if user.email is not None:
            mail.later(send(user, user.email, device))

    async def send(user: UserRow, email: str, device: Device) -> None:
        organisation = await organisations.by_id(user.organisation_id)
        if organisation is not None:
            await mail.signed_in(
                email, user.name, organisation.name, organisation.slug, device.client, device.agent
            )

    return notice


async def _start(services: Services, trading: bool) -> None:
    """Migrate, then check the paper account's books. Nothing trades before that is done.

    If the database is down, prices are served anyway and this is tried again until it works.
    """

    async def prepare() -> None:
        set_caller(Caller())  # the app itself, whoever ran in this task before
        if services.settings.auto_migrate:
            await migrate(services.engine)
        await services.organisations.check()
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
            except NotKeptApart:
                log.exception("organisations_not_kept_apart")
                signal.raise_signal(signal.SIGTERM)  # better down than open
                return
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
