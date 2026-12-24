"""What the integrations ``nse_prices`` and ``bse_prices`` have in common."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Literal

from harness.tools import Health, Tool, ToolError
from pydantic import Field

from harness_api.integrations.spec import IntegrationJob, IntegrationSettings

if TYPE_CHECKING:
    from harness_api.services import Services
    from harness_api.settings import Settings

Source = Literal["nse", "bse"]


class PriceSettings(IntegrationSettings):
    terms_checked: bool = Field(
        default=False,
        title="Our use of these files fits the exchange's terms",
        description="Somebody read the terms, or there is a licence. Nothing is downloaded before.",
    )


def integration_of(source: str) -> str:
    return f"{source}_prices"


def in_env(source: Source) -> Callable[[Settings], bool]:
    return lambda env: source in env.daily_prices


def _need_terms(chosen: PriceSettings) -> None:
    if not chosen.terms_checked:
        raise ToolError(
            "Read the exchange's terms for its price files first, and say so in the settings here."
        )


class PriceSource:
    """It has no tools of its own: the prices reach every screen and tool from the store."""

    def __init__(self, services: Services, source: Source) -> None:
        self.name = integration_of(source)
        self.title = f"{source.upper()} daily prices"
        self._services = services
        self._source = source

    def tools(self) -> Iterable[Tool]:
        return ()

    async def status(self) -> tuple[Health, str]:
        from harness_api.data_status import daily_status

        (now,) = await daily_status(self._services.sessions, [self._source], datetime.now(UTC))
        last = now["last_complete_session"]
        if now["problem"]:
            return Health.DEGRADED, now["problem"]
        if last is None:
            return Health.DEGRADED, "No day is stored yet. Load past days in the Data panel."
        said = f"Last complete day: {last.day} {last:%B %Y}."
        if now["late"]:
            return Health.DEGRADED, f"{said} Newer prices are late."
        if now["gap_count"]:
            return Health.DEGRADED, f"{said} {now['gap_count']} earlier days are missing."
        return Health.OK, said


def connect(source: Source) -> Callable[[Services, PriceSettings], Awaitable[PriceSource]]:
    async def start(services: Services, chosen: PriceSettings) -> PriceSource:
        _need_terms(chosen)
        return PriceSource(services, source)

    return start


def check(source: Source) -> Callable[[Services, PriceSettings], Awaitable[tuple[Health, str]]]:
    async def ask(services: Services, chosen: PriceSettings) -> tuple[Health, str]:
        """Reads the newest file that should be there. Nothing is saved."""
        from harness_api.data_status import due_at, trading_days
        from harness_api.worker.jobs.ingest import daily_source

        _need_terms(chosen)
        now = datetime.now(UTC)
        days = trading_days(source, now.date() - timedelta(days=14), now.date())
        day = max(day for day in days if due_at(day) <= now)
        files = daily_source(source, services.settings.market_data_dir, timeout=8)
        try:
            file = await asyncio.to_thread(files.fetch, day)
        except Exception as error:  # a refusal, no network or a page in place of the file
            return Health.DOWN, f"The file of {day} can't be read ({type(error).__name__})."
        if file.status != "ok":
            return Health.DEGRADED, f"The exchange has no file for {day} yet."
        return Health.OK, f"The file of {day} has {len(file.bars)} prices."

    return ask


def jobs(source: Source) -> Callable[[Services], Mapping[str, IntegrationJob]]:
    def make(services: Services) -> Mapping[str, IntegrationJob]:
        from harness_api.worker.jobs.ingest import DailyPrices, daily_source
        from harness_api.worker.queue import JobQueue

        prices = DailyPrices(
            daily_source(source, services.settings.market_data_dir),
            JobQueue(services.sessions),
            services.sessions,
        )
        # One plan queues all of its kinds.
        return {
            kind: IntegrationJob(run, prices.plan if kind == f"{source}_daily" else None)
            for kind, run in prices.functions().items()
        }

    return make
