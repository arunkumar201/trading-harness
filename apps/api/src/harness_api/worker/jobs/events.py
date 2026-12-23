"""Collects news and world events every five minutes, also while nobody looks at the news."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

from harness.tools import ToolUnavailable

from harness_api.worker.queue import NewJob
from harness_api.worker.runner import JobFunction, Run
from harness_api.world_events import EventStore
from harness_api.worldmonitor.connector import WorldMonitorConnector

KIND = "collect_events"
_EVERY_MINUTES = 5


def plan(now: datetime) -> Iterator[NewJob]:
    """Only the job of this moment. The feed holds no old news, so there is nothing to catch up."""
    now = now.astimezone(UTC)
    slot = now.replace(minute=now.minute - now.minute % _EVERY_MINUTES)
    yield NewJob(f"{KIND}:{slot:%Y-%m-%dT%H:%MZ}", KIND)


def collect(worldmonitor: WorldMonitorConnector, store: EventStore) -> JobFunction:
    async def job(run: Run) -> None:
        reading = await worldmonitor.events(patient=True)
        if reading.value is None:
            raise ToolUnavailable(reading.detail)
        new = await store.save(reading.value.events)
        await run.save({"read": len(reading.value.events), "new": new})

    return job
