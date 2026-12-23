"""The real API serving the built web app on sample data, for the browser tests.

Prices end on a fixed day, so the run is the same on any date. A test writes a command to stdin:
``next-session`` closes one more trading day, ``expire`` ages every login past its end, and
``forecasts`` makes the forecasts of the newest day with a model that trains in seconds.
"""

from __future__ import annotations

import asyncio
import sqlite3
import sys
import threading
from datetime import date, datetime
from functools import partial
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from harness.calendar import IST
from harness.market import SyntheticProvider
from harness_api.app import create_app
from harness_api.forecasts import Forecasts
from harness_api.services import Overrides
from harness_api.settings import Settings
from harness_prediction import DEFAULT_SPECS, TrainSettings
from harness_prediction.models import LightGbmSettings

FIRST_SESSION = date(2026, 12, 18)


class Demo(SyntheticProvider):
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


def make_forecasts(app: FastAPI, provider: Demo, clock: Clock) -> None:
    services, session = app.state.services, provider.last_session()
    quick = TrainSettings(
        min_train_sessions=600,
        test_sessions=120,
        calibration_blocks=2,
        bootstrap_rounds=100,
        lightgbm=LightGbmSettings(trees=5),
    )
    maker = Forecasts(
        services.settings.forecasts_dir, provider, specs=DEFAULT_SPECS[:1], settings=quick
    )
    prices = partial(SyntheticProvider, end=session)
    asyncio.run(maker.make(session, prices, services.alerts.service, clock))
    maker.close()


def obey(app: FastAPI, provider: Demo, clock: Clock, database: Path) -> None:
    for line in sys.stdin:
        command = line.strip()
        if command == "next-session":
            provider.next_session()
            clock.set(provider.last_session())
        elif command == "forecasts":
            make_forecasts(app, provider, clock)
        elif command == "expire":
            with sqlite3.connect(database, timeout=10) as db:
                db.execute("UPDATE login_sessions SET expires_at = '2000-01-01 00:00:00.000000'")
        else:
            raise ValueError(f"unknown command {command}")
        print(f"done {command}", flush=True)


def main() -> None:
    port, database = int(sys.argv[1]), Path(sys.argv[2])
    provider, clock = Demo(end=FIRST_SESSION), Clock()
    app = create_app(
        Settings(database_url=f"sqlite:///{database}"),
        Overrides(
            provider=provider,
            provider_factory=partial(SyntheticProvider, end=FIRST_SESSION),
            clock=clock,
            make_forecasts=False,  # each test starts a server
        ),
    )
    threading.Thread(target=obey, args=(app, provider, clock, database), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
