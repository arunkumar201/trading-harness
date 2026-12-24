"""The job that loads each session's NSE file for the app's own prices."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any, cast

import pytest
from harness_api.worker.jobs.app_prices import KIND, AppPrices, plan
from harness_api.worker.runner import Failed, NotYet, Run

DAY = date(2026, 12, 23)
SAME_EVENING = datetime(2026, 12, 23, 13, tzinfo=UTC)
TWO_DAYS_LATER = datetime(2026, 12, 25, 13, tzinfo=UTC)


class _Run:
    def __init__(self) -> None:
        self.payload = {"day": DAY.isoformat()}
        self.saved: dict[str, Any] = {}

    async def save(self, progress: dict[str, Any]) -> None:
        self.saved = progress


async def work(now: datetime, *, has: bool = False, load: Any = lambda _: 5) -> dict[str, Any]:
    run = _Run()
    job = AppPrices(has=lambda _: has, load=load, clock=lambda: now).functions()[KIND]
    await job(cast("Run", run))
    return run.saved


def _missing(_: date) -> int:
    raise RuntimeError("404")


def test_the_plan_names_the_sessions_of_the_last_week_without_the_weekend() -> None:
    days = [job.payload["day"] for job in plan(datetime(2026, 12, 23, 15, tzinfo=UTC))]
    assert days == [f"2026-12-{day}" for day in (16, 17, 18, 21, 22, 23)]


async def test_a_session_is_loaded_once() -> None:
    assert await work(SAME_EVENING) == {"status": "ok", "rows": 5}
    assert await work(SAME_EVENING, has=True, load=_missing) == {"status": "ok"}


async def test_a_missing_file_is_asked_for_again_and_fails_after_a_day() -> None:
    with pytest.raises(NotYet, match="404"):
        await work(SAME_EVENING, load=_missing)
    with pytest.raises(Failed, match="404"):
        await work(TWO_DAYS_LATER, load=_missing)
