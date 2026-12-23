"""Shared by the tests of background jobs. The fixtures are in ``conftest.py``."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from harness_api.worker.queue import Job, JobQueue, JobStatus

START = datetime(2026, 12, 21, 12, 30, tzinfo=UTC)  # a session day, 18:00 IST

MakeQueue = Callable[..., JobQueue]


class FakeClock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now

    def forward(self, **amount: float) -> None:
        self.now += timedelta(**amount)


async def until(check: Callable[[], Awaitable[bool]], seconds: float = 30) -> None:
    async with asyncio.timeout(seconds):
        while not await check():  # noqa: ASYNC110 - it asks the database
            await asyncio.sleep(0.02)


async def ended(queue: JobQueue, key: str, seconds: float = 30) -> Job:
    async def check() -> bool:
        job = await queue.get(key)
        return job is not None and job.status not in (JobStatus.QUEUED, JobStatus.RUNNING)

    await until(check, seconds)
    job = await queue.get(key)
    assert job is not None
    return job
