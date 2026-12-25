"""Asks the worker for the daily prices of past sessions.

    python -m harness_api.worker.backfill nse 2026-01-01 2026-12-18

Asking again is safe: sessions that are complete are left alone. For ``nse`` it asks for the splits
and bonuses of those days too, so that they don't show as price jumps.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import date

from harness.calendar import CalendarGap

from harness_api.db import create_engine, create_sessions
from harness_api.settings import Settings
from harness_api.worker.jobs import share_actions
from harness_api.worker.jobs.ingest import backfill_job
from harness_api.worker.queue import JobQueue


async def ask(settings: Settings, source: str, start: date, end: date) -> str:
    """Returns what to tell the person."""
    job = backfill_job(source, start, end)
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        queue = JobQueue(create_sessions(engine))
        new = await queue.run_again(job)
        actions = source == "nse" and await queue.run_again(share_actions.for_days(start, end))
    finally:
        await engine.dispose()
    too = " So are the splits and bonuses of those days." if actions else ""
    if source not in settings.daily_prices:
        return (
            f"{job.key} is queued.{too} It waits until {source} is on, in Admin > Integrations or "
            "in DAILY_PRICES."
        )
    if new:
        return f"{job.key} is queued.{too}"
    return f"{job.key} is already waiting, or was cancelled."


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
