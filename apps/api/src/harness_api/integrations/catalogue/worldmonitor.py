"""WorldMonitor: news and world events, from its own server that this app reads over HTTP."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from harness.tools import Health
from pydantic import Field

from harness_api.cache import MemoryCache
from harness_api.integrations.spec import (
    EnvValue,
    IntegrationJob,
    IntegrationSettings,
    IntegrationSpec,
)
from harness_api.worldmonitor.client import McpClient
from harness_api.worldmonitor.connector import WorldMonitorConnector

if TYPE_CHECKING:
    from harness_api.services import Services
    from harness_api.settings import Settings

ID = "worldmonitor"


class WorldMonitorSettings(IntegrationSettings):
    cache_seconds: float = Field(
        default=60, ge=0, le=3600, title="Seconds before the news is read again"
    )
    timeout_seconds: float = Field(default=5, gt=0, le=60, title="Seconds to wait for an answer")
    page_wait_seconds: float = Field(
        default=2.5, gt=0, le=30, title="Seconds a page waits before it shows older news"
    )


def _defaults(env: Settings) -> WorldMonitorSettings:
    """As they were set before there was a screen for them, whatever the limits above say."""
    return WorldMonitorSettings.model_construct(
        cache_seconds=env.worldmonitor_cache_seconds,
        timeout_seconds=env.worldmonitor_timeout_seconds,
        page_wait_seconds=env.worldmonitor_page_wait_seconds,
    )


def _shows_sample(env: Settings) -> bool:
    from harness_api.integrations.switches import on_sample

    return on_sample(SPEC, env)


def _client(services: Services, chosen: WorldMonitorSettings) -> McpClient:
    env = services.settings
    return McpClient(
        env.env_value("WORLDMONITOR_URL") or "",
        env.env_value("WORLDMONITOR_API_KEY"),
        timeout=chosen.timeout_seconds,
        transport=services.overrides.transports.get(ID),
    )


async def _connect(services: Services, chosen: WorldMonitorSettings) -> WorldMonitorConnector:
    # The news page reads this connector also while it is off, for the news that is stored.
    connector = services.worldmonitor
    if _shows_sample(services.settings):
        connector.on_sample = True
        return connector
    connector.use(
        _client(services, chosen), ttl=chosen.cache_seconds, page_wait=chosen.page_wait_seconds
    )
    return connector


async def _check(services: Services, chosen: WorldMonitorSettings) -> tuple[Health, str]:
    if _shows_sample(services.settings):
        from harness_api.worldmonitor.sample import DETAIL

        return Health.DEGRADED, DETAIL
    connector = WorldMonitorConnector(_client(services, chosen), MemoryCache())
    try:
        reading = await connector.events(patient=True)
    finally:
        await connector.close()
    return reading.health, reading.detail


def _jobs(services: Services) -> Mapping[str, IntegrationJob]:
    from harness_api.worker.jobs import events

    run = events.collect(services.worldmonitor, services.world_events)
    return {
        events.KIND: IntegrationJob(run, None if _shows_sample(services.settings) else events.plan)
    }


SPEC = IntegrationSpec(
    id=ID,
    title="WorldMonitor",
    summary="World news, conflicts, disasters and world market quotes, linked to Indian stocks.",
    category="news",
    licence="AGPL-3.0. It runs as a separate server, and none of its code is in this app. "
    "Headlines belong to their publishers: show them with their source and link.",
    adds=(
        "World headlines in the News panel. Stored ones stay",
        "Stock impacts from real headlines instead of made-up samples",
        "Two chat tools: world events and world market data",
        "News collected every five minutes",
    ),
    settings=WorldMonitorSettings,
    env=(
        EnvValue("WORLDMONITOR_URL", "Address of its server", secret=False),
        EnvValue("WORLDMONITOR_API_KEY", "Its key", required=False),
    ),
    setup="Run scripts/worldmonitor.sh on the server. It starts WorldMonitor and fills in both "
    "values. Then restart this app.",
    has_sample=True,
    processes=("api", "worker"),
    on_by_default=lambda env: env.worldmonitor_url is not None,
    defaults=_defaults,
    connect=_connect,
    check=_check,
    jobs=_jobs,
)
