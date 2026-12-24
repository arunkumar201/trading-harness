"""Collects the macro series four times a day.

macro:2026-12-21T06:00Z
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, date, datetime, timedelta

import structlog

from harness_api.openbb.client import OpenBBClient, OpenBBError
from harness_api.openbb.series import Series
from harness_api.openbb.store import MacroStore
from harness_api.worker.queue import NewJob
from harness_api.worker.runner import JobFunction, Run

log = structlog.get_logger("harness_api.openbb")

KIND = "macro"
_EVERY_HOURS = 6
_FIRST = timedelta(days=5 * 365)
_CORRECTIONS = timedelta(days=400)
"""How far back a value may still be corrected. Monthly figures change for about a year."""


def plan(now: datetime) -> Iterator[NewJob]:
    now = now.astimezone(UTC)
    slot = now.replace(hour=now.hour - now.hour % _EVERY_HOURS, minute=0)
    yield NewJob(f"{KIND}:{slot:%Y-%m-%dT%H:%MZ}", KIND)


async def collect_one(client: OpenBBClient, store: MacroStore, series: Series, today: date) -> int:
    has = bool((await store.read(series.id, today - _CORRECTIONS)).points)
    points = await client.series(series.id, today - (_CORRECTIONS if has else _FIRST))
    return await store.save(series.id, points)


def collect(
    client: Callable[[], OpenBBClient], store: MacroStore, wanted: Callable[[], Sequence[Series]]
) -> JobFunction:
    async def job(run: Run) -> None:
        asked, today = wanted(), datetime.now(UTC).date()
        openbb = client()
        new, failed = 0, []
        try:
            await openbb.verify()  # never take a number from a version we may not use
            for series in asked:
                try:
                    new += await collect_one(openbb, store, series, today)
                except OpenBBError as error:  # the others may still come
                    failed.append(f"{series.id}: {error}")
                    log.warning("macro_series_failed", series=series.id, reason=str(error))
                await run.save({"new": new, "failed": failed})
        finally:
            await openbb.close()
        if asked and len(failed) == len(asked):
            raise OpenBBError(failed[0])

    return job


__all__ = ["KIND", "collect", "collect_one", "plan"]
