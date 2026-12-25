"""Asks the worker for the daily prices of past sessions.

    python -m harness_api.worker.backfill nse 2026-01-01 2026-12-18

Asking again is safe: sessions that are complete are left alone.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import date

from harness.calendar import CalendarGap

from harness_api.db import create_engine, create_sessions
from harness_api.settings import Settings
from harness_api.worker.jobs.ingest import backfill_job
from harness_api.worker.queue import JobQueue


async def ask(settings: Settings, source: str, start: date, end: date) -> str:
    """Returns what to tell the person."""
    job = backfill_job(source, start, end)
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        new = await JobQueue(create_sessions(engine)).run_again(job)
    finally:
        await engine.dispose()
    if source not in settings.daily_prices:
        return (
            f"{job.key} is queued. It waits until {source} is on, in Admin > Integrations or in "
            "DAILY_PRICES."
        )
    return f"{job.key} is queued." if new else f"{job.key} is already waiting, or was cancelled."


def main() -> None:
    parser = argparse.ArgumentParser(description="Asks the worker for past daily prices.")
    parser.add_argument("source", choices=["sample", "nse", "bse"])
    parser.add_argument("start", type=date.fromisoformat, help="such as 2026-01-01")
    parser.add_argument("end", type=date.fromisoformat)
    asked = parser.parse_args()
    try:
        print(asyncio.run(ask(Settings(), asked.source, asked.start, asked.end)))
    except (CalendarGap, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
