"""Queues the jobs that are due by the clock.

A plan says which jobs should exist now. It is asked again and again, by every worker, and each
key is queued once. So a plan should also name the jobs of the last days: then a worker that was
off catches up by itself.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
from collections.abc import Awaitable, Callable, Iterable, Sequence
from datetime import datetime
from typing import cast

import structlog

from harness_api.worker.queue import JobQueue, NewJob, utc_now

log = structlog.get_logger("harness_api.worker.scheduler")

# Gets the time now, with a zone. It runs in a thread, so it may read files. An async one asks the
# database and runs here.
Plan = Callable[[datetime], Iterable[NewJob] | Awaitable[Iterable[NewJob]]]


class Scheduler:
    def __init__(
        self,
        queue: JobQueue,
        plans: Sequence[Plan],
        *,
        clock: Callable[[], datetime] = utc_now,
        every_seconds: float = 30.0,
    ) -> None:
        self._queue = queue
        self._plans = plans
        self._clock = clock
        self._every = every_seconds
        self._failing: set[Plan] = set()
        self._queued: set[str] = set()  # so the database is not asked about each key every time

    async def work(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            await self.look()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), self._every)

    async def look(self) -> int:
        """Queue what is due now. Returns how many jobs are new."""
        added = 0
        for plan in self._plans:
            try:
                for job in await _due(plan, self._clock()):
                    if job.key in self._queued:
                        continue
                    if await self._queue.add(job):
                        added += 1
                        log.info("job_queued", key=job.key, kind=job.kind)
                    self._queued.add(job.key)
                self._failing.discard(plan)
            except Exception:  # one bad plan, or a database that is away, must not end the rest
                if plan not in self._failing:  # once until it works again, not at every look
                    log.exception("job_plan_failed", plan=getattr(plan, "__qualname__", repr(plan)))
                self._failing.add(plan)
        return added


async def _due(plan: Plan, now: datetime) -> list[NewJob]:
    if inspect.iscoroutinefunction(plan):
        return list(await plan(now))
    return await asyncio.to_thread(lambda: list(cast("Iterable[NewJob]", plan(now))))
