"""Keeps the daily prices of one source complete.

Four kinds of job, here for the source ``nse``:

    nse_daily:2026-12-21                 that session's prices, from 18:00 IST, every 15 minutes
                                         until the file is there
    nse_late:2026-12-21                  at 08:00 IST the next day: an alert if they are missing
    nse_repair:2026-12-21                at 21:00 IST: queues the daily job of each older session
                                         that is missing
    nse_backfill:2026-01-01:2026-12-18   every session from one day to another

A session is complete when its bars are in the store and its row says so. The bars go first, so a
worker that dies between the two leaves a session that is done again, which changes no bar.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from pathlib import Path

import httpx
import pyarrow.compute as pc  # type: ignore[import-untyped]  # ships no types
import structlog
from harness.calendar import IST
from harness_market import BarStore
from harness_market.providers import BseDailySource, NseDailySource, SampleSource
from harness_market.providers.exchange_files import DailyFile, FileFormatError, http_fetch
from prometheus_client import Counter

from harness_api.data_status import SAMPLE, PriceDays, due_at, late_at, trading_days
from harness_api.db import Sessions
from harness_api.worker.queue import JobQueue, JobStatus, NewJob, utc_now
from harness_api.worker.runner import JobFunction, NotYet, Run, in_thread

log = structlog.get_logger("harness_api.worker.jobs.ingest")

LATE = Counter(
    "daily_prices_late_total",
    "Sessions whose daily prices were still missing at 08:00 IST the next day",
    ["source"],
)

_LOOK_AGAIN = timedelta(minutes=15)
_REPAIR_FROM = time(21, 0)
_CATCH_UP = timedelta(days=7)
"""A worker that was off for longer leaves the older sessions to the repair job."""
_BATCH = 20
"""Sessions per write of a backfill. Each write saves the whole year again as a new version."""


@dataclass(frozen=True, slots=True)
class DailySource:
    name: str
    bar_source: str
    """What its bars say in ``source``. The live feed keeps bars in the same store."""
    store: BarStore
    fetch: Callable[[date], DailyFile]
    """Blocks. Raises ``httpx.HTTPError`` or ``OSError`` when the exchange can't be reached."""


def daily_source(name: str, folder: Path, *, timeout: float = 30.0) -> DailySource:
    if name == SAMPLE:
        return sample_source(folder, SampleSource())
    files = (NseDailySource if name == "nse" else BseDailySource)(http_fetch(timeout))
    return DailySource(name, files.name, BarStore(folder, synthetic=False), files.day)


def sample_source(folder: Path, sample: SampleSource) -> DailySource:
    def fetch(day: date) -> DailyFile:
        bars = sample.daily(sample.instruments(), day, day)
        return DailyFile("NSE", day, "ok" if bars else "missing", bars=bars)

    store = BarStore(folder, synthetic=True, adjusted=sample.adjusted)
    return DailySource(SAMPLE, sample.name, store, fetch)


def backfill_job(source: str, start: date, end: date) -> NewJob:
    """Raises ``CalendarGap`` when the calendar can't answer for these days."""
    if not trading_days(source, start, end):
        raise ValueError(f"There is no trading day from {start} to {end}.")
    kind = f"{source}_backfill"
    days = {"start": start.isoformat(), "end": end.isoformat()}
    return NewJob(f"{kind}:{start}:{end}", kind, days)


class _Unreachable(Exception):
    pass


class DailyPrices:
    def __init__(
        self,
        source: DailySource,
        queue: JobQueue,
        sessions: Sessions,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._source = source
        self._name = source.name
        self._queue = queue
        self._days = PriceDays(sessions, source.name)
        self._clock = clock
        # One file at a time, so the source's pause between two files holds for all jobs.
        self._one = asyncio.Lock()
        LATE.labels(source.name)  # so it starts at 0 and the first late session shows as a rise

    def functions(self) -> Mapping[str, JobFunction]:
        return {
            f"{self._name}_daily": self._daily,
            f"{self._name}_late": self._late,
            f"{self._name}_repair": self._repair,
            f"{self._name}_backfill": self._backfill,
        }

    def plan(self, now: datetime) -> list[NewJob]:
        today = now.astimezone(IST).date()
        return [
            job
            for day in trading_days(self._name, today - _CATCH_UP, today)
            for job in (
                self._job("daily", day, due_at(day)),
                self._job("repair", day, datetime.combine(day, _REPAIR_FROM, IST)),
                self._job("late", day, late_at(day)),
            )
        ]

    def _job(self, what: str, day: date, run_after: datetime | None = None) -> NewJob:
        kind = f"{self._name}_{what}"
        return NewJob(f"{kind}:{day}", kind, {"day": day.isoformat()}, run_after)

    async def _daily(self, run: Run) -> None:
        day = date.fromisoformat(run.payload["day"])
        if not await self._missing([day]):
            await run.save({"status": "ok"})
            return
        try:
            file = await self._fetch(day)
        except _Unreachable as error:
            file = DailyFile(self._name, day, "failed", error=str(error))
        (file,) = await self._keep([file])
        # An older session gets one look here. The repair job asks again after the next session.
        if file.status != "ok" and self._clock() < due_at(day + timedelta(days=1)):
            raise NotYet(file.error, _LOOK_AGAIN)
        await run.save({"status": file.status, "rejected_rows": len(file.rejected)})

    async def _late(self, run: Run) -> None:
        day = date.fromisoformat(run.payload["day"])
        status = await self._days.status(day)
        if status is None:
            # After a pause of the worker both jobs are due at once. The daily one goes first.
            daily = await self._queue.get(self._job("daily", day).key)
            if daily is not None and daily.status in (JobStatus.QUEUED, JobStatus.RUNNING):
                raise NotYet("The daily job has not run yet.", timedelta(minutes=1))
        if status != "ok":
            LATE.labels(self._name).inc()
            log.error("daily_prices_late", source=self._name, day=day.isoformat())
        await run.save({"late": status != "ok"})

    async def _repair(self, run: Run) -> None:
        if await self._queue.is_active(f"{self._name}_backfill"):
            raise NotYet("A backfill is not finished yet.", _LOOK_AGAIN)
        first = await self._days.first()
        last = date.fromisoformat(run.payload["day"]) - timedelta(days=1)
        if first is None or first > last:
            return
        days = trading_days(self._name, first, last)
        said, stored = await self._look(days)
        await self._days.save(
            DailyFile(self._name, day, "missing", error="Its prices are gone from the store.")
            for day in sorted(said - stored)
        )
        complete = said & stored
        gaps = [day for day in days if day not in complete]
        queued = [await self._queue.run_again(self._job("daily", day)) for day in gaps]
        await run.save({"gaps": len(gaps), "queued": sum(queued)})

    async def _backfill(self, run: Run) -> None:
        start, end = (date.fromisoformat(run.payload[name]) for name in ("start", "end"))
        days = trading_days(self._name, start, end)
        todo = await self._missing(days)
        done, not_ok = len(days) - len(todo), 0
        await run.save({"sessions": len(days), "done": done, "not_ok": 0})
        for batch in _batches(todo):
            files = []
            problem = None
            for day in batch:
                try:
                    files.append(await self._fetch(day))
                except _Unreachable as error:
                    problem = error
                    break
            files = await self._keep(files)
            done += len(files)
            not_ok += sum(file.status != "ok" for file in files)
            await run.save({"sessions": len(days), "done": done, "not_ok": not_ok})
            if problem is not None:
                raise problem  # the runner tries again, and what is stored stays

    async def _fetch(self, day: date) -> DailyFile:
        async with self._one:
            try:
                file = await in_thread(self._source.fetch, day)
            except FileFormatError as error:
                return DailyFile(self._name, day, "failed", error=str(error))
            except (httpx.HTTPError, OSError) as error:
                raise _Unreachable(f"{type(error).__name__}: {error}") from error
        if file.status == "ok" and not file.bars:
            return replace(file, status="failed", error="The file holds no price that can be used.")
        if file.status != "ok":
            return replace(file, status="missing", error=file.error or "There is no file yet.")
        return file

    async def _keep(self, files: list[DailyFile]) -> list[DailyFile]:
        """The bars, then the rows, as the text at the top says."""
        bars = [bar for file in files for bar in file.bars]
        if bars:
            await in_thread(self._source.store.write, bars)
        await self._days.save(files)
        for file in files:
            log.info(
                "daily_prices",
                source=self._name,
                day=file.day.isoformat(),
                status=file.status,
                rows=len(file.bars),
                rejected=len(file.rejected),
            )
        return files

    async def _missing(self, days: Sequence[date]) -> list[date]:
        """Those that are not complete, oldest first."""
        said, stored = await self._look(days)
        complete = said & stored
        return [day for day in days if day not in complete]

    async def _look(self, days: Sequence[date]) -> tuple[set[date], set[date]]:
        """The days whose row says ok, and the days with bars in the store.

        In this order: a job that ends in between has saved its bars before its row, so a day
        that is only in the first set has really lost its bars.
        """
        if not days:
            return set(), set()
        said = await self._days.complete(days[0], days[-1])
        stored: set[date] = set()
        for year in range(days[0].year, days[-1].year + 1):  # to keep little in memory
            start, end = max(days[0], date(year, 1, 1)), min(days[-1], date(year, 12, 31))
            stored |= await in_thread(self._stored, start, end)
        return said, stored

    def _stored(self, start: date, end: date) -> set[date]:
        table = self._source.store.read_table("1d", None, start, end)
        mine = table.filter(pc.field("source") == self._source.bar_source)
        starts = mine["start"].unique().to_pylist()
        return {start.astimezone(IST).date() for start in starts}


def _batches(days: Sequence[date]) -> list[list[date]]:
    """At most ``_BATCH`` days of one year, since each year is one file."""
    batches: list[list[date]] = []
    for day in days:
        if not batches or len(batches[-1]) == _BATCH or batches[-1][0].year != day.year:
            batches.append([])
        batches[-1].append(day)
    return batches
