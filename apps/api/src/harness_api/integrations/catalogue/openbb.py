"""OpenBB: US rates, energy prices, the rupee and inflation, from its own service over HTTP."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from harness.tools import Health, ToolError
from pydantic import Field

from harness_api.integrations.spec import (
    EnvValue,
    IntegrationJob,
    IntegrationSettings,
    IntegrationSpec,
)

if TYPE_CHECKING:
    from fastapi import APIRouter

    from harness_api.openbb.client import OpenBBClient
    from harness_api.openbb.connector import MacroConnector
    from harness_api.services import Services
    from harness_api.settings import Settings

ID = "openbb"


class OpenBBSettings(IntegrationSettings):
    terms_checked: bool = Field(
        default=False,
        title="Our use fits FRED's terms",
        description="They cover showing, storing and AI use of the data. Somebody read them, or "
        "there is a permission. Nothing is collected before.",
    )
    rates: bool = Field(default=True, title="US interest rates")
    commodities: bool = Field(default=True, title="Oil and gas prices")
    currency: bool = Field(default=True, title="The rupee and the dollar")
    inflation: bool = Field(default=True, title="US consumer prices")
    india: bool = Field(
        default=False,
        title="India's prices and 10-year yield",
        description="These belong to the OECD. Check its terms too.",
    )
    chat_may_read: bool = Field(
        default=False,
        title="Let the chat read these series",
        description="Check first that the terms allow it for an AI model.",
    )
    timeout_seconds: float = Field(default=20, ge=1, le=120, title="Seconds to wait for an answer")

    def groups(self) -> list[str]:
        names = ("rates", "commodities", "currency", "inflation", "india")
        return [name for name in names if getattr(self, name)]


def shows_sample(env: Settings) -> bool:
    from harness_api.integrations.switches import on_sample

    return on_sample(SPEC, env)


def _client(services: Services, chosen: OpenBBSettings) -> OpenBBClient:
    from harness_api.openbb.client import OpenBBClient

    env = services.settings
    return OpenBBClient(
        env.env_value("OPENBB_URL") or "",
        env.env_value("OPENBB_USERNAME"),
        env.env_value("OPENBB_PASSWORD"),
        timeout=chosen.timeout_seconds,
        transport=services.overrides.transports.get(ID),
    )


def _need_terms(chosen: OpenBBSettings) -> None:
    if not chosen.terms_checked:
        raise ToolError("Read FRED's terms of use first, and say so in the settings here.")


async def _connect(services: Services, chosen: OpenBBSettings) -> MacroConnector:
    from harness_api.openbb.connector import MacroConnector
    from harness_api.openbb.store import MacroStore
    from harness_api.worker.queue import JobQueue

    if shows_sample(services.settings):
        from harness_api.openbb.sample import SampleStore

        return MacroConnector(
            None,
            SampleStore(),
            JobQueue(services.sessions),
            chosen.groups(),
            chat=chosen.chat_may_read,
        )
    _need_terms(chosen)
    store, queue = MacroStore(services.sessions), JobQueue(services.sessions)
    client = _client(services, chosen)
    return MacroConnector(client, store, queue, chosen.groups(), chat=chosen.chat_may_read)


async def _check(services: Services, chosen: OpenBBSettings) -> tuple[Health, str]:
    """Its version, its sources, and one real series, so a missing FRED key shows."""
    from datetime import UTC, datetime, timedelta

    if shows_sample(services.settings):
        from harness_api.openbb.sample import DETAIL

        return Health.DEGRADED, DETAIL
    _need_terms(chosen)
    client = _client(services, chosen)
    try:
        await client.verify()
        since = datetime.now(UTC).date() - timedelta(days=30)
        points = await client.series("DGS10", since)
    finally:
        await client.close()
    if not points:
        return Health.DEGRADED, "OpenBB answers, but it has no US 10-year yield for this month."
    return Health.OK, f"US 10-year yield: {points[-1].value:g}% on {points[-1].day}."


def _jobs(services: Services) -> Mapping[str, IntegrationJob]:
    from harness_api.openbb import job
    from harness_api.openbb.connector import chosen_series
    from harness_api.openbb.store import MacroStore

    def chosen() -> OpenBBSettings:
        return services.integrations.settings(ID, OpenBBSettings)

    run = job.collect(
        lambda: _client(services, chosen()),
        MacroStore(services.sessions),
        lambda: chosen_series(chosen().groups()),
    )
    return {job.KIND: IntegrationJob(run, None if shows_sample(services.settings) else job.plan)}


def _router() -> APIRouter:
    from harness_api.openbb.routes import router

    return router


SPEC = IntegrationSpec(
    id=ID,
    title="OpenBB macro data",
    summary="US rates, oil and gas, the rupee and inflation, with the Indian stocks they bear on.",
    category="data",
    licence="OpenBB 5 and later is Apache-2.0, and runs as a separate service. Version 4, "
    "openbb-yfinance and openbb-econdb are AGPL-3.0 and are refused. The numbers come from FRED, "
    "whose terms need a notice, and some belong to others.",
    adds=(
        "A Macro panel: rates, oil and gas, the rupee and inflation, each with its past",
        "The stocks that each series bears on, by hand-written rules",
        "New values four times a day. Stored ones stay",
        "Two chat tools, if you allow them",
    ),
    settings=OpenBBSettings,
    env=(
        EnvValue("OPENBB_URL", "Address of its service", secret=False),
        EnvValue("OPENBB_USERNAME", "Its user name", required=False, secret=False),
        EnvValue("OPENBB_PASSWORD", "Its password", required=False),
    ),
    setup="Put FRED_API_KEY in .env and run scripts/openbb.sh on the server. It installs OpenBB in "
    "a folder of its own, fills in these values and starts it. Then restart this app.",
    has_sample=True,
    processes=("api", "worker"),
    connect=_connect,
    check=_check,
    jobs=_jobs,
    router=_router,
    viewer_tools=("list_macro_series", "get_macro_series"),
)
