"""Takes in Upstox's list of NSE and BSE shares at 07:30 IST on each weekday.

stock_list:2026-12-21
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, time
from pathlib import Path
from typing import Any

import httpx
import structlog
from harness.calendar import IST
from harness_market.providers.exchange_files import Fetch

from harness_api.db import Sessions
from harness_api.listings.sync import from_upstox, write_list_names
from harness_api.worker.queue import NewJob
from harness_api.worker.runner import Failed, JobFunction, Run

log = structlog.get_logger("harness_api.listings.job")

KIND = "stock_list"
_AT = time(7, 30)


def plan(now: datetime) -> Iterator[NewJob]:
    today = now.astimezone(IST).date()
    if today.weekday() < 5:
        yield NewJob(f"{KIND}:{today}", KIND, {}, datetime.combine(today, _AT, IST))


def collect(sessions: Sessions, folder: Path, fetch: Fetch | None = None) -> JobFunction:
    async def job(run: Run) -> None:
        done: dict[str, Any] = {}
        refused, unreached = [], []
        for exchange in ("NSE", "BSE"):  # one bad file doesn't hold up the other
            try:
                report = await from_upstox(sessions, exchange, fetch=fetch)
            except httpx.HTTPError as error:
                unreached.append(f"{exchange}: {type(error).__name__}")
                continue
            if report.refused:
                refused.append(f"{exchange}: {report.refused}")
                continue
            done[exchange] = {**report.counts, "for_review": report.review[:50]}
        if done:
            await write_list_names(sessions, folder)
        await run.save({**done, "refused": refused, "unreached": unreached})
        if unreached:  # tried again, and a list that is already in stays as it is
            raise ConnectionError(f"Upstox's list: {', '.join(unreached)}")
        if refused:
            log.warning("stock_list_refused", why=refused)
            raise Failed(" ".join(refused))

    return job
