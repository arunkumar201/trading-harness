"""With sample prices the worker trains its own model, so a fresh install has forecasts."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from api_support import LAST_SESSION, make_provider
from harness.calendar import IST
from harness_api.audit import Audit
from harness_api.db import create_engine, create_sessions
from harness_api.forecasts import ForecastRecord, Models, Stage
from harness_api.worker.jobs.forecast import NightlyForecasts, provider_prices
from harness_api.worker.jobs.sample_model import SampleModels
from harness_api.worker.queue import JobStatus
from harness_api.worker.runner import JobRunner
from harness_api.worker.scheduler import Scheduler
from harness_prediction import DEFAULT_SPECS, TrainSettings
from harness_prediction.models import LightGbmSettings
from job_support import MakeQueue, ended
from sqlalchemy import text

FAST = TrainSettings(
    min_train_sessions=200,
    test_sessions=60,
    calibration_blocks=2,
    lightgbm=LightGbmSettings(trees=5),
    bootstrap_rounds=100,
)
# The morning after the last sample session, when the market has opened again.
NEXT_MIDDAY = datetime(2026, 12, 21, 12, 0, tzinfo=IST).astimezone(UTC)


async def test_the_worker_trains_a_sample_model_once_and_forecasts_with_it(
    jobs_url: str, make_queue: MakeQueue, tmp_path: Path
) -> None:
    engine = create_engine(jobs_url)
    sessions = create_sessions(engine)
    queue, audit, provider = make_queue(), Audit("test"), make_provider()
    nightly = NightlyForecasts(queue, sessions, audit, tmp_path, provider_prices(provider))
    models = Models(sessions, audit)
    samples = SampleModels(
        models,
        nightly,
        partial(make_provider),
        tmp_path,
        wanted=True,
        settings=FAST,
        clock=lambda: NEXT_MIDDAY,
    )
    keys = [f"sample_model:{spec.key}" for spec in DEFAULT_SPECS]
    try:
        scheduler = Scheduler(queue, [samples.plan])
        assert await scheduler.look() == len(keys)
        stop = asyncio.Event()
        runner = JobRunner(queue, samples.functions(), poll_seconds=0.05)
        task = asyncio.create_task(runner.work(stop))
        try:
            for key in keys:
                job = await ended(queue, key, seconds=120)
                assert job.status is JobStatus.DONE, job.error
        finally:
            stop.set()
            await task

        found = await models.list()
        kinds = [(m.stage, m.is_sample, m.approved) for m in found]
        assert kinds == [(Stage.SHADOW, True, False)] * 2
        record = ForecastRecord(sessions, provider_prices(provider).calendar)
        for model in found:
            assert await record.has(model.id, LAST_SESSION)
        async with engine.connect() as connection:
            rows = await connection.execute(text("SELECT DISTINCT is_sample FROM forecasts"))
            assert [bool(row[0]) for row in rows] == [True]
        # Nothing new the next time a worker looks.
        assert await Scheduler(queue, [samples.plan]).look() == 0
    finally:
        await engine.dispose()


async def test_real_prices_get_no_sample_model(tmp_path: Path) -> None:
    samples = SampleModels(None, None, make_provider, tmp_path, wanted=False)  # type: ignore[arg-type]
    assert samples.plan(NEXT_MIDDAY) == []
