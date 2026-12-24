"""Runs the jobs of the queue: retries, progress, cancel, and one run per key at a time.

A job is an async function that gets a :class:`Run`. Write it so that running it again is safe,
because it does run again when its worker dies in the middle.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable, Mapping
from datetime import timedelta
from typing import Any

import structlog
from prometheus_client import Counter

from harness_api.context import FIRST_ORGANISATION, Caller, acting_as
from harness_api.worker.queue import Job, JobQueue, JobStatus

log = structlog.get_logger("harness_api.worker.runner")

ENDED = Counter(
    "jobs_ended_total", "Runs of background jobs, by how they ended", ["kind", "outcome"]
)

_FIRST_WAIT = timedelta(seconds=10)
_LONGEST_WAIT = timedelta(hours=1)
_STOP_SECONDS = 3.0


class NotYet(Exception):
    """Raise it when a job can't start yet. It runs again after ``wait``, without using up a try."""

    def __init__(self, reason: str, wait: timedelta) -> None:
        super().__init__(reason)
        self.wait = wait


class Failed(Exception):
    """Raise it when another try would end the same way. The job fails at once, with this text."""


class LostJob(Exception):
    """This run no longer has the job, so it must write nothing more."""


class Run:
    """What a job gets: its payload, what an earlier run saved, and a way to save more."""

    def __init__(self, job: Job, queue: JobQueue) -> None:
        self.key = job.key
        self.payload = job.payload
        self.progress = job.progress
        self._job = job
        self._queue = queue

    async def save(self, progress: Mapping[str, Any]) -> None:
        """Keep this for people to see, and for the next run if this one dies."""
        if not await self._queue.save_progress(self._job, progress):
            raise LostJob(self.key)
        self.progress = dict(progress)


JobFunction = Callable[[Run], Awaitable[None]]


async def in_thread[T](work: Callable[..., T], *arguments: Any) -> T:
    """Run blocking work in a thread, and on a cancel wait for it to end.

    A thread can't be stopped. With plain ``asyncio.to_thread`` a cancelled job would look ended
    while its thread still writes. So keep each piece of work here short.
    """
    task = asyncio.create_task(asyncio.to_thread(work, *arguments))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.wait({task})
        if not task.cancelled():
            task.exception()  # seen, so Python doesn't warn about it
        raise


class JobRunner:
    def __init__(
        self,
        queue: JobQueue,
        functions: Mapping[str, JobFunction],
        *,
        slots: int = 4,
        poll_seconds: float = 1.0,
        first_wait: timedelta = _FIRST_WAIT,
        is_on: Callable[[str], bool] = lambda kind: True,
    ) -> None:
        """``functions`` is by kind. Jobs of other kinds are left for a worker that knows them.

        ``is_on`` is asked about a kind all the time. While it says no, none of that kind starts,
        and one that runs is cancelled."""
        self._queue = queue
        self._functions = functions
        self._slots = slots
        self._poll = poll_seconds
        self._first_wait = first_wait
        self._is_on = is_on
        for kind in functions:  # so that the first failure shows as a rise
            ENDED.labels(kind, "failed")

    async def work(self, stop: asyncio.Event) -> None:
        """Run jobs until ``stop`` is set. Then the running ones go back to the queue."""
        running: set[asyncio.Task[None]] = set()
        stopping = asyncio.create_task(stop.wait())
        failing = False
        try:
            while not stop.is_set():
                pause = self._poll
                if len(running) < self._slots:
                    held_at = time.monotonic()
                    try:
                        job = await self._queue.claim([*filter(self._is_on, self._functions)])
                        failing = False
                    except Exception:  # the database may be away; try again rather than die
                        if not failing:  # once per outage, not once a second
                            log.exception("job_claim_failed")
                        failing, job, pause = True, None, max(self._poll, 5.0)
                    if job is not None:
                        running.add(asyncio.create_task(self._run(job, held_at, stop)))
                        continue
                await asyncio.wait(
                    {stopping, *running}, timeout=pause, return_when=asyncio.FIRST_COMPLETED
                )
                running = {task for task in running if not task.done()}
            await asyncio.gather(*running)
        finally:
            stopping.cancel()
            for task in running:
                task.cancel()
            await asyncio.gather(*running, return_exceptions=True)

    async def _run(self, job: Job, held_at: float, stop: asyncio.Event) -> None:
        log.info("job_started", key=job.key, kind=job.kind, attempt=job.attempts)
        # From here on, what the job reads and saves is that of whoever asked for it.
        with acting_as(Caller(organisation_id=job.organisation_id or FIRST_ORGANISATION)):
            task = asyncio.ensure_future(self._functions[job.kind](Run(job, self._queue)))
        try:
            why = await self._watch(job, task, held_at, stop)
            outcome = await self._finish(job, task, why)
        except Exception:
            # The job stays as it is. Its lease lapses, and then it runs again.
            log.exception("job_end_not_saved", key=job.key)
        else:
            ENDED.labels(job.kind, outcome).inc()
            log.info("job_ended", key=job.key, kind=job.kind, outcome=outcome)
        finally:
            task.cancel()

    async def _watch(
        self, job: Job, task: asyncio.Future[None], held_at: float, stop: asyncio.Event
    ) -> str | None:
        """Renew the lease until ``task`` has ended. Returns why it was told to stop, if it was."""
        lease = self._queue.lease_seconds
        why: str | None = None
        stopped_at: float | None = None
        while not task.done():
            await asyncio.wait({task}, timeout=self._poll)
            if task.done():
                break
            found: str | None = None
            now = time.monotonic()
            try:
                async with asyncio.timeout(lease / 3):
                    beat = await self._queue.beat(job)
            except Exception as error:
                log.warning("job_beat_failed", key=job.key, error=type(error).__name__)
                # End well before another worker may take the job.
                if now - held_at > lease / 2:
                    found = "lost"
            else:
                held_at = now
                found = None if beat == "ok" else beat
            if not self._is_on(job.kind):
                found = found or "off"
            if stop.is_set():
                stopped_at = stopped_at or now
                if now - stopped_at >= _STOP_SECONDS:
                    found = found or "stop"
            if found is not None and why is None:
                why = found
                task.cancel()
        return why

    async def _finish(self, job: Job, task: asyncio.Future[None], why: str | None) -> str:
        """Save how it ended. Returns that in one word, for the log."""
        queue = self._queue
        if why == "lost":
            return "lost"
        if task.cancelled() and why == "cancel":
            return "cancelled" if await queue.end(job, JobStatus.CANCELLED) else "lost"
        if task.cancelled() and why == "off":
            ended = await queue.end(job, JobStatus.CANCELLED, "It was turned off.")
            return "cancelled" if ended else "lost"
        if task.cancelled() and why == "stop":
            return "put_back" if await queue.put_back(job, timedelta(), count=False) else "lost"
        # A job that was cancelled by something else has failed like any other.
        error = asyncio.CancelledError() if task.cancelled() else task.exception()
        if error is None:
            return "done" if await queue.end(job, JobStatus.DONE) else "lost"
        if isinstance(error, LostJob):
            return "lost"
        if isinstance(error, NotYet):
            saved = await queue.put_back(job, error.wait, str(error), count=False)
            return "not_yet" if saved else "lost"
        if isinstance(error, Failed):
            return "failed" if await queue.end(job, JobStatus.FAILED, str(error)) else "lost"
        log.error("job_failed", key=job.key, attempt=job.attempts, exc_info=error)
        text = f"{type(error).__name__}: {error}"
        if job.attempts >= queue.max_attempts:
            return "failed" if await queue.end(job, JobStatus.FAILED, text) else "lost"
        wait = min(self._first_wait * 2 ** (job.attempts - 1), _LONGEST_WAIT)
        return "retry" if await queue.put_back(job, wait, text, count=True) else "lost"
