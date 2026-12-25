"""The real API serving the built web app on sample data, for the browser tests.

Prices end on a fixed day, so the run is the same on any date. A test writes a command to stdin:
``next-session`` closes one more trading day, ``expire`` ages every login past its end, and ``idle``
leaves each 45 seconds until it ends for lack of use. ``STOCKS`` in the environment is how many
stocks there are, for a test that needs more than the sample companies.
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
import sys
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from functools import partial
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from harness.calendar import IST
from harness.domain import Instrument
from harness.market import SyntheticProvider
from harness_api.app import create_app
from harness_api.services import Overrides
from harness_api.settings import Settings
from harness_api.worker.jobs import backtest_jobs
from harness_api.worker.queue import JobQueue
from harness_api.worker.runner import JobRunner

FIRST_SESSION = date(2026, 12, 18)


class Demo(SyntheticProvider):
    def __init__(self, end: date, stocks: int) -> None:
        super().__init__(end=end)
        for n in range(stocks - len(self._instruments)):
            name = f"MORE{n:03d}"
            self._instruments.append(Instrument(symbol=name, name=f"{name} (demo)", sector="More"))

    def next_session(self) -> None:
        assert self._end is not None
        self._end = self._calendar.next_session(self._end)


class Clock:
    """Starts after the close of the prices' last day and runs on from there."""

    def __init__(self) -> None:
        self.set(FIRST_SESSION)

    def set(self, day: date) -> None:
        self._offset = datetime(day.year, day.month, day.day, 16, tzinfo=IST) - datetime.now(IST)

    def __call__(self) -> datetime:
        return datetime.now(IST) + self._offset


def obey(provider: Demo, clock: Clock, database: Path) -> None:
    for line in sys.stdin:
        command = line.strip()
        if command == "next-session":
            provider.next_session()
            clock.set(provider.last_session())
        elif command == "expire":
            with sqlite3.connect(database, timeout=10) as db:
                db.execute("UPDATE login_sessions SET expires_at = '2000-01-01 00:00:00.000000'")
        elif command == "idle":
            used = datetime.now(UTC) - timedelta(minutes=59, seconds=15)
            with sqlite3.connect(database, timeout=10) as db:
                db.execute(
                    "UPDATE login_sessions SET last_seen_at = ?",
                    (used.strftime("%Y-%m-%d %H:%M:%S.%f"),),
                )
        else:
            raise ValueError(f"unknown command {command}")
        print(f"done {command}", flush=True)


def with_backtest_worker(app: FastAPI) -> None:
    """Whole backtests are a job for the worker, so run that one part of it beside the API."""
    started = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with started(app):
            services = app.state.services
            stop = asyncio.Event()
            runner = JobRunner(JobQueue(services.sessions), backtest_jobs(services))
            work = asyncio.create_task(runner.work(stop))
            try:
                yield
            finally:
                stop.set()
                await work

    app.router.lifespan_context = lifespan


def main() -> None:
    port, database = int(sys.argv[1]), Path(sys.argv[2])
    provider = Demo(FIRST_SESSION, stocks=int(os.environ.get("STOCKS", "0")))
    clock = Clock()
    app = create_app(
        Settings(database_url=f"sqlite:///{database}"),
        Overrides(
            provider=provider,
            provider_factory=partial(SyntheticProvider, end=FIRST_SESSION),
            clock=clock,
        ),
    )
    with_backtest_worker(app)
    threading.Thread(target=obey, args=(provider, clock, database), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
