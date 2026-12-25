"""With sample prices the worker trains its own model, so a fresh install has forecasts."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest
from api_support import LAST_SESSION, make_provider
from harness.calendar import IST
from harness_api.audit import Audit
from harness_api.backtests import Worker
from harness_api.db import create_engine, create_sessions
from harness_api.forecasts import ForecastRecord, Models, Stage
from harness_api.worker.jobs import sample_model
from harness_api.worker.jobs.forecast import NightlyForecasts, provider_prices
from harness_api.worker.jobs.sample_model import SampleModels
from harness_api.worker.queue import JobStatus
from harness_api.worker.runner import JobRunner, NotYet
from harness_api.worker.scheduler import Scheduler
from harness_prediction import DEFAULT_SPECS, ForecastSpec, TrainSettings
from harness_prediction.models import LightGbmSettings
from harness_prediction.runs import load_runs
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
    jobs_url: str, make_queue: MakeQueue, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two are enough to see it work, and each takes a while. The record reads the real time and
    # refuses a forecast whose last day is over, so these are the two that look furthest ahead.
    specs = DEFAULT_SPECS[2:]
    monkeypatch.setattr(sample_model, "DEFAULT_SPECS", specs)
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
    keys = [f"sample_model:{spec.key}" for spec in specs]
    try:
        scheduler = Scheduler(queue, [samples.plan])
        assert await scheduler.look() == len(keys)
        stop = asyncio.Event()
        runner = JobRunner(queue, samples.functions(), poll_seconds=0.05)
        task = asyncio.create_task(runner.work(stop))
        try:
            for key in keys:
                job = await ended(queue, key, seconds=240)
                assert job.status is JobStatus.DONE, job.error
        finally:
            stop.set()
            await task

        found = await models.list()
        kinds = [(m.stage, m.is_sample, m.approved) for m in found]
        assert kinds == [(Stage.SHADOW, True, False)] * len(specs)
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


def test_there_is_a_sample_model_for_each_horizon(tmp_path: Path) -> None:
    samples = SampleModels(None, None, make_provider, tmp_path, wanted=True)  # type: ignore[arg-type]
    planned = [str(job.payload["spec"]) for job in samples.plan(NEXT_MIDDAY)]
    assert [spec.split("_")[0] for spec in planned] == ["h1", "h5", "h10", "h20"]


async def test_training_leaves_slots_for_other_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    class NoModels:
        async def list(self, stages: object) -> list[object]:
            return []

    going, most = 0, 0

    async def slow(*_: object) -> str:
        nonlocal going, most
        going += 1
        most = max(most, going)
        await asyncio.sleep(0.05)
        going -= 1
        raise RuntimeError("far enough")

    monkeypatch.setattr(Worker, "run", slow)
    samples = SampleModels(NoModels(), None, make_provider, Path(), wanted=True)  # type: ignore[arg-type]
    run = samples.functions()["sample_model"]

    def one(spec: ForecastSpec) -> Awaitable[None]:
        return run(SimpleNamespace(payload={"spec": spec.key}))  # type: ignore[arg-type]

    ends = await asyncio.gather(*map(one, DEFAULT_SPECS), return_exceptions=True)
    assert most == 2
    assert [type(end) for end in ends] == [RuntimeError, RuntimeError, NotYet, NotYet]
    with pytest.raises(RuntimeError):  # a failed training gives its place back
        await one(DEFAULT_SPECS[0])


async def test_a_sample_run_says_which_commit_trained_it(tmp_path: Path) -> None:
    """A release has no git, so only the app knows."""

    class Retired:
        async def list(self, stages: object) -> list[object]:
            return []

        async def add(self, *_: object) -> bool:
            return True

        async def get(self, model_id: str) -> None:
            return None

    async def save(result: object) -> None:
        pass

    samples = SampleModels(
        Retired(),  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        make_provider,
        tmp_path,
        wanted=True,
        settings=FAST,
        commit="abc123",
    )
    spec = DEFAULT_SPECS[0].key
    run = SimpleNamespace(payload={"spec": spec}, save=save)
    await samples.functions()["sample_model"](run)  # type: ignore[arg-type]
    (record,) = load_runs(tmp_path)
    assert record.commit == "abc123"


async def test_real_prices_get_no_sample_model(tmp_path: Path) -> None:
    samples = SampleModels(None, None, make_provider, tmp_path, wanted=False)  # type: ignore[arg-type]
    assert samples.plan(NEXT_MIDDAY) == []
