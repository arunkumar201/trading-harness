"""Loads each session's NSE file for the app's own prices, when ``MARKET_PROVIDER`` is bhavcopy.

One job for each session, ``app_prices:2026-12-21``: from 18:00 IST, every 15 minutes until the file
is there. After a day without it the job fails, which raises the alert JobsFailing. The first years
are loaded by hand, as infra/README.md says.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta

import structlog
from harness.calendar import IST
from harness.nse_sync import has_session, load_session

from harness_api.data_status import due_at, trading_days
from harness_api.worker.queue import NewJob, utc_now
from harness_api.worker.runner import Failed, JobFunction, NotYet, Run, in_thread

log = structlog.get_logger("harness_api.worker.jobs.app_prices")

KIND = "app_prices"
_LOOK_AGAIN = timedelta(minutes=15)
_CATCH_UP = timedelta(days=7)


def plan(now: datetime) -> list[NewJob]:
    today = now.astimezone(IST).date()
    return [
        NewJob(f"{KIND}:{day}", KIND, {"day": day.isoformat()}, due_at(day))
        for day in trading_days("nse", today - _CATCH_UP, today)
    ]


class AppPrices:
    def __init__(
        self,
        *,
        has: Callable[[date], bool] = has_session,
        load: Callable[[date], int] = load_session,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._has = has
        self._load = load
        self._clock = clock
        # Two sessions of one year are in the same file.
        self._one = asyncio.Lock()

    def functions(self) -> Mapping[str, JobFunction]:
        return {KIND: self._run}

    async def _run(self, run: Run) -> None:
        day = date.fromisoformat(run.payload["day"])
        async with self._one:
            if await in_thread(self._has, day):
                await run.save({"status": "ok"})
                return
            try:
                rows = await in_thread(self._load, day)
            except Exception as error:  # no file yet, NSE can't be reached, or it can't be read
                text = f"{type(error).__name__}: {error}"
                log.warning("app_prices_missing", day=day.isoformat(), error=text)
                if self._clock() < due_at(day + timedelta(days=1)):
                    raise NotYet(text, _LOOK_AGAIN) from error
                raise Failed(text) from error
        log.info("app_prices", day=day.isoformat(), rows=rows)
        await run.save({"status": "ok", "rows": rows})
