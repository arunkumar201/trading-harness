"""Upstox's public list of every share on NSE and BSE, for the search."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING

from harness.tools import Health, Tool, ToolError
from pydantic import Field

from harness_api.integrations.spec import IntegrationJob, IntegrationSettings, IntegrationSpec

if TYPE_CHECKING:
    from harness_api.services import Services

ID = "stock_list"
TITLE = "List of NSE and BSE shares"


class StockListSettings(IntegrationSettings):
    terms_checked: bool = Field(
        default=False,
        title="Our use of Upstox's files fits their terms",
        description="Somebody read the terms. Nothing is downloaded before.",
    )


def _need_terms(chosen: StockListSettings) -> None:
    if not chosen.terms_checked:
        raise ToolError("Read the terms of Upstox's files first, and say so in the settings here.")


class StockList:
    """It has no tools of its own: the shares reach the search from the database."""

    name, title = ID, TITLE

    def __init__(self, services: Services) -> None:
        self._sessions = services.sessions

    def tools(self) -> Iterable[Tool]:
        return ()

    async def status(self) -> tuple[Health, str]:
        from sqlalchemy import select

        from harness_api.db import ListingSyncRow

        said, health = [], Health.OK
        async with self._sessions() as session:
            for exchange in ("NSE", "BSE"):
                newest = select(ListingSyncRow).where(ListingSyncRow.exchange == exchange)
                last = await session.scalar(newest.order_by(ListingSyncRow.id.desc()).limit(1))
                if last is None:
                    health = Health.DEGRADED
                    said.append(f"{exchange}: not synced yet, it is at 07:30 IST on weekdays.")
                elif last.result != "ok":
                    health = Health.DEGRADED
                    said.append(f"{exchange}: the last list was refused. {last.detail}")
                else:
                    day = last.file_date
                    said.append(
                        f"{exchange}: {last.counts['shares']} shares, as of {day.day} {day:%B %Y}."
                    )
        return health, " ".join(said)


async def _connect(services: Services, chosen: StockListSettings) -> StockList:
    _need_terms(chosen)
    return StockList(services)


async def _check(services: Services, chosen: StockListSettings) -> tuple[Health, str]:
    """Downloads NSE's list. Nothing is saved."""
    from harness_market.listings import download_list

    _need_terms(chosen)
    try:
        found = await asyncio.to_thread(download_list, "NSE")
    except Exception as error:  # a refusal, no network or a page in place of the file
        return Health.DOWN, f"Upstox's file can't be read ({type(error).__name__})."
    return Health.OK, f"Upstox's NSE file has {len(found.shares)} shares."


def _jobs(services: Services) -> Mapping[str, IntegrationJob]:
    from harness_api.listings import job

    run = job.collect(services.sessions, services.settings.market_data_dir)
    return {job.KIND: IntegrationJob(run, job.plan)}


SPEC = IntegrationSpec(
    id=ID,
    title=TITLE,
    summary="Every listed share, so that any of them can be searched for and opened.",
    category="data",
    licence="The files are Upstox's, and its policy bars showing its market data to other users. "
    "The list comes from the exchanges, and NSE's terms ban collecting it by machine and using it "
    "for practice trading. Keep this app private until you have a licence.",
    adds=(
        "A new list of NSE and BSE shares at 07:30 IST each weekday",
        "Search by name, ticker, scrip code or ISIN over all of them",
    ),
    settings=StockListSettings,
    setup="Without the switch: python -m harness_api.listings sync --file <a saved file>.",
    processes=("api", "worker"),
    connect=_connect,
    check=_check,
    jobs=_jobs,
)
