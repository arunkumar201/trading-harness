"""Collects splits and bonuses from NSE each evening, before the prices of the day are read.

    nse_actions:2026-12-21                 the last 30 days, and those announced for the next 30
    nse_actions:2025-01-01:2026-12-18      the days of a backfill

What could not be read is named in the job's progress, for a person to add to the file by hand.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import date, datetime, time, timedelta
from pathlib import Path

import httpx
import structlog
from harness.calendar import IST
from harness_market import ShareActionFile
from harness_market.providers.nse_actions import FetchList, http_actions, read_actions

from harness_api.worker.queue import NewJob
from harness_api.worker.runner import Failed, JobFunction, Run, in_thread

log = structlog.get_logger("harness_api.worker.jobs.share_actions")

KIND = "nse_actions"
_FROM = time(17, 30)
_AROUND = timedelta(days=30)
_AT_ONCE = timedelta(days=365)


def plan(now: datetime) -> Iterator[NewJob]:
    today = now.astimezone(IST).date()
    if today.weekday() < 5:
        days = {"start": (today - _AROUND).isoformat(), "end": (today + _AROUND).isoformat()}
        yield NewJob(f"{KIND}:{today}", KIND, days, datetime.combine(today, _FROM, IST))


def for_days(start: date, end: date) -> NewJob:
    return NewJob(
        f"{KIND}:{start}:{end}", KIND, {"start": start.isoformat(), "end": end.isoformat()}
    )


def collect(
    folder: Path, wanted: Callable[[], bool], fetch: FetchList | None = None
) -> JobFunction:
    """``wanted`` is asked at each run."""
    file, ask = ShareActionFile(folder), fetch or http_actions()

    async def job(run: Run) -> None:
        if not wanted():
            await run.save({"skipped": True})
            return
        start, end = (date.fromisoformat(run.payload[name]) for name in ("start", "end"))
        new, unread = 0, []
        while start <= end:
            last = min(end, start + _AT_ONCE)
            try:
                found = read_actions(await in_thread(ask, start, last))
            except httpx.HTTPError as error:
                raise ConnectionError(f"NSE's list: {type(error).__name__}") from None
            except ValueError as error:
                raise Failed(str(error)) from None
            new += await in_thread(file.add_actions, found.actions)
            unread += found.unread
            start = last + timedelta(days=1)
        if unread:
            log.warning("share_actions_unread", count=len(unread), first=unread[0])
        await run.save({"new": new, "unread": unread[:50]})

    return job
