"""Loads what companies told NSE, when ``ANNOUNCEMENTS_SYNC`` is on. Its text is untrusted.

One job for each session, ``announcements:2026-12-21``: from 18:00 IST, every 15 minutes until the
day's announcements are there. It also loads the days since the session before, and that session
again, for what companies said late in the evening and on days without trading. After a day without
an answer the job fails, which raises the alert JobsFailing. Each try shows in ``daily_status``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta

import structlog
from harness.calendar import IST
from harness_market.announcement_sync import load_announcements

from harness_api.data_status import ANNOUNCEMENTS, PriceDays, due_at, trading_days
from harness_api.worker.queue import NewJob, utc_now
from harness_api.worker.runner import Failed, JobFunction, NotYet, Run, in_thread

log = structlog.get_logger("harness_api.worker.jobs.announcements")

KIND = "announcements"
_LOOK_AGAIN = timedelta(minutes=15)
_CATCH_UP = timedelta(days=7)
_LONGEST_BREAK = timedelta(days=14)


def plan(now: datetime) -> list[NewJob]:
    today = now.astimezone(IST).date()
    return [
        NewJob(f"{KIND}:{day}", KIND, {"day": day.isoformat()}, due_at(day))
        for day in trading_days(ANNOUNCEMENTS, today - _CATCH_UP, today)
    ]


class AnnouncementDays:
    def __init__(
        self,
        days: PriceDays,
        *,
        load: Callable[[date], int] = load_announcements,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._days = days
        self._load = load
        self._clock = clock
        # The days of one year are in the same file.
        self._one = asyncio.Lock()

    def functions(self) -> Mapping[str, JobFunction]:
        return {KIND: self._run}

    async def _run(self, run: Run) -> None:
        day = date.fromisoformat(run.payload["day"])
        since = trading_days(ANNOUNCEMENTS, day - _LONGEST_BREAK, day)[-2]
        total = rows = 0
        async with self._one:
            try:
                for passed in range((day - since).days + 1):
                    rows = await in_thread(self._load, since + timedelta(days=passed))
                    total += rows
                if not rows:  # some company says something every session
                    raise ValueError(f"NSE gave no announcement for {day}.")
            except Exception as error:  # NSE can't be reached, or its answer can't be read
                text = f"{type(error).__name__}: {error}"
                log.warning("announcements_missing", day=day.isoformat(), error=text)
                await self._days.mark(day, "failed", error=text)
                if self._clock() < due_at(day + timedelta(days=1)):
                    raise NotYet(text, _LOOK_AGAIN) from error
                raise Failed(text) from error
        await self._days.mark(day, "ok", rows=rows)
        log.info("announcements", day=day.isoformat(), rows=total)
        await run.save({"status": "ok", "rows": total})
