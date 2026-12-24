"""Shared by the tests that need a worker for the tests of lead rules."""

from __future__ import annotations

import asyncio
import resource
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from api_support import LAST_SESSION, Client, DemoProvider, make_provider, until
from harness.market import SyntheticProvider
from harness_api.lead_tests import KIND
from harness_api.worker.jobs.lead_test import LeadTestJob
from harness_api.worker.queue import JobQueue
from harness_api.worker.runner import JobRunner

RULE_TESTS = "/api/v1/leads/rule-tests"


class StuckProvider(DemoProvider):
    def panel(self, *_: Any, **__: Any) -> Any:
        time.sleep(60)


class HungryProvider(DemoProvider):
    """Runs out of memory if its process has a limit, as in ``api_support``."""

    def panel(self, *args: Any, **kwargs: Any) -> Any:
        if resource.getrlimit(resource.RLIMIT_DATA)[0] == resource.RLIM_INFINITY:
            return super().panel(*args, **kwargs)
        raise MemoryError


def make_stuck_provider() -> StuckProvider:
    return StuckProvider(end=LAST_SESSION)


def make_hungry_provider() -> HungryProvider:
    return HungryProvider(end=LAST_SESSION)


@asynccontextmanager
async def lead_test_worker(
    client: Client,
    factory: Callable[[], SyntheticProvider] = make_provider,
    *,
    seconds: float = 60,
    memory_mb: int = 2048,
) -> AsyncIterator[None]:
    """A worker beside the app that tests lead rules, as the real one does."""
    stop = asyncio.Event()
    job = LeadTestJob(factory, seconds=seconds, memory_mb=memory_mb)
    runner = JobRunner(JobQueue(client.services.sessions), {KIND: job}, poll_seconds=0.1)
    working = asyncio.create_task(runner.work(stop))
    try:
        yield
    finally:
        stop.set()
        await working


async def lead_test_in(client: Client, test_id: str, state: str) -> Any:
    """The test, once it is in this state."""
    found: Any = None

    async def there() -> bool:
        nonlocal found
        found = (await client.get(f"{RULE_TESTS}/{test_id}")).json()
        return bool(found["state"] == state)

    await until(there, 60)
    return found
