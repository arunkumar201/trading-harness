"""An admin trains, reads and moves models from the app. The worker does each of these."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import date
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from api_support import Client, Connect, make_provider
from harness.calendar import SessionCalendar
from harness.market import DataMeta, Panel
from harness_api.audit import Audit
from harness_api.forecasts import Models
from harness_api.training.jobs import Asked, ModelJobs, first_day, training_data
from harness_api.training.settings import LightGbmIntegration, read_moves
from harness_api.worker.jobs.forecast import trading_days
from harness_api.worker.queue import JobQueue, JobStatus, NewJob
from harness_api.worker.runner import JobRunner
from harness_market.session import EXTRA_HOLIDAYS, SPECIAL
from harness_prediction import DEFAULT_SPECS, FileModelRegistry, ModelStatus, TrainSettings
from harness_prediction.models import LightGbmSettings
from harness_prediction.runs import load_runs
from harness_prediction.types import DataKind
from job_support import ended, until

URL = "/api/v1/admin/models"
SPEC = DEFAULT_SPECS[0].key
FAST = TrainSettings(
    min_train_sessions=200,
    test_sessions=120,
    calibration_blocks=2,
    lightgbm=LightGbmSettings(trees=3),
    bootstrap_rounds=100,
)


@asynccontextmanager
async def working(client: Client, folder: Path, **changes: Any) -> AsyncIterator[JobQueue]:
    """A worker beside the app, with a training that takes seconds."""
    services = client.services
    queue = JobQueue(services.sessions)
    jobs = ModelJobs(
        queue,
        Models(services.sessions, services.audit),
        partial(make_provider),
        folder,
        LightGbmIntegration,
        lambda: date(2026, 12, 18),
        **{"sample": True, "made_up": FAST, **changes},
    )
    stop = asyncio.Event()
    task = asyncio.create_task(JobRunner(queue, jobs.functions(), poll_seconds=0.05).work(stop))
    try:
        yield queue
    finally:
        stop.set()
        await task


async def post(client: Client, path: str, body: Mapping[str, Any], status: int = 202) -> Any:
    reply = await client.post(f"{URL}{path}", json=dict(body))
    assert reply.status_code == status, reply.text
    return reply.json()


async def view(client: Client) -> Any:
    reply = await client.get(URL)
    assert reply.status_code == 200, reply.text
    return reply.json()


async def test_train_read_and_move_a_model(connect: Connect, tmp_path: Path) -> None:
    async with connect() as client, working(client, tmp_path) as queue:
        before = await view(client)
        assert before["models"] == [] and before["prices"]["is_sample"] is True
        asked = await post(client, "/trainings", {"spec": SPEC})
        assert asked["state"] == "queued" and asked["by"] == "local"
        job = await ended(queue, f"train_model:{asked['id']}", seconds=120)
        assert job.status is JobStatus.DONE, job.error

        found = await view(client)
        (model,) = found["models"]
        assert found["trainings"][0]["model"] == model["id"]
        # The run is written down, so that it can be listed and repeated.
        (run,) = load_runs(tmp_path)
        assert (run.state, run.model_id) == ("done", model["id"])
        assert run.years == LightGbmIntegration().years
        assert (model["stage"], model["approved"], model["is_sample"]) == ("candidate", False, True)
        assert "real_data" in model["failed_checks"]
        assert model["checks"] > len(model["failed_checks"])

        # Everything about the tests, and no forecast of any stock.
        detail = (await client.get(f"{URL}/{model['id']}")).json()
        report = detail["report"]
        assert {c["name"] for c in report["compared"]} >= {"lightgbm", "base_rate", "equal_weight"}
        assert [c["head"] for c in report["calibration"]] == [
            "prob_positive",
            "prob_target",
            "prob_loss",
        ]
        assert all(c["groups"] for c in report["calibration"])
        assert len(report["checks"]) == model["checks"] and report["challenge"] is None

        # It failed checks, so nobody can promote it.
        reply = await post(
            client, f"/{model['id']}/stage", {"stage": "active", "reason": "I like it"}, 409
        )
        assert "every check" in reply["error"]["message"]
        moved = await post(
            client, f"/{model['id']}/stage", {"stage": "shadow", "reason": "On trial"}
        )
        assert moved["model"]["moving_to"] == "shadow"
        key = (await queue.newest(["model_stage"], 1))[0].key
        assert (await ended(queue, key)).status is JobStatus.DONE
        (model,) = (await view(client))["models"]
        assert (model["stage"], model["stage_reason"], model["moving_to"]) == (
            "shadow",
            "On trial",
            None,
        )
        assert await queue.get(f"forecast:2026-12-18:{model['id']}") is not None

        # The worker made the changes, but the log says who asked for them.
        entries = (await client.get("/api/v1/audit")).json()["entries"]
        actors = {e["action"]: e["actor"] for e in entries if e["action"].startswith("model.")}
        assert actors == {"model.stage": "local", "model.added": "local"}


async def test_the_worker_refuses_what_the_screen_would_too(
    connect: Connect, tmp_path: Path
) -> None:
    async with connect() as client, working(client, tmp_path) as queue:
        asked = await post(client, "/trainings", {"spec": SPEC})
        await ended(queue, f"train_model:{asked['id']}", seconds=120)
        model_id = (await view(client))["models"][0]["id"]
        what = {"model": model_id, "by": "Asha", "reason": "Because"}
        await queue.add(NewJob("model_stage:a", "model_stage", {**what, "stage": "active"}))
        job = await ended(queue, "model_stage:a")
        assert job.status is JobStatus.FAILED and "every check" in (job.error or "")
        # Someone changes a file of the model on the disk.
        file = next(p for p in (tmp_path / "models").rglob("*") if p.suffix == ".txt")
        file.write_bytes(file.read_bytes() + b"\n")
        await queue.add(NewJob("model_stage:b", "model_stage", {**what, "stage": "shadow"}))
        assert (await ended(queue, "model_stage:b")).status is JobStatus.FAILED
        assert (await view(client))["models"][0]["stage"] == "candidate"


async def test_a_waiting_training_can_be_cancelled_and_is_not_asked_twice(client: Client) -> None:
    asked = await post(client, "/trainings", {"spec": SPEC})
    await post(client, "/trainings", {"spec": SPEC}, 409)
    await post(client, "/trainings", {"spec": "h7_t0.1_l0.1"}, 422)
    done = await post(client, f"/trainings/{asked['id']}/cancel", {}, 200)
    assert done["state"] == "cancelled"
    await post(client, f"/trainings/{asked['id']}/cancel", {}, 409)
    await post(client, "/trainings", {"spec": SPEC})
    assert (await client.get(f"{URL}/no-such-model")).status_code == 404


async def test_the_copied_inputs_need_their_switch(client: Client) -> None:
    body = {"spec": SPEC, "features": "core+alpha158"}
    reply = await post(client, "/trainings", body, 409)
    assert reply["error"]["code"] == "integration_off"
    change = {"revision": 0, "enabled": True}
    assert (await client.patch("/api/v1/integrations/qlib", json=change)).status_code == 200
    assert (await post(client, "/trainings", body))["features"] == "core+alpha158"


async def test_a_challenger_waits_and_stops_with_its_switch(
    connect: Connect, tmp_path: Path
) -> None:
    on: set[str] = set()
    slow = FAST.model_copy(update={"lightgbm": LightGbmSettings(trees=2000)})
    async with (
        connect() as client,
        working(client, tmp_path, is_on=on.__contains__, made_up=slow) as queue,
    ):
        key, what = "train_model:x", {"spec": SPEC, "features": "core+alpha158", "by": "Asha"}
        await queue.add(NewJob(key, "train_model", what))

        async def waits() -> bool:
            job = await queue.get(key)
            return job is not None and "until the Qlib" in (job.error or "")

        await until(waits)
        job = await queue.get(key)
        assert job is not None and (job.status, job.attempts) == (JobStatus.QUEUED, 0)

        on.add("qlib")
        await queue.add(NewJob("train_model:y", "train_model", what))

        async def runs() -> bool:
            job = await queue.get("train_model:y")
            return job is not None and job.status is JobStatus.RUNNING

        await until(runs)
        on.clear()
        job = await ended(queue, "train_model:y", seconds=30)
        assert job.status is JobStatus.FAILED and job.error == (
            "The Qlib Alpha158 inputs were turned off."
        )
        assert (await view(client))["models"] == []


async def test_a_training_that_takes_too_long_says_so(connect: Connect, tmp_path: Path) -> None:
    async with connect() as client, working(client, tmp_path) as queue:
        jobs = ModelJobs(
            queue,
            Models(client.services.sessions, Audit("test")),
            partial(make_provider),
            tmp_path,
            lambda: LightGbmIntegration.model_construct(
                most_stocks=20, years=2, hours=0.0001, memory_mb=4096, real_moves=[]
            ),
            lambda: date(2026, 12, 18),
            sample=True,
        )
        job = await _run_once(jobs, queue)
    assert job.status is JobStatus.FAILED and "took longer" in (job.error or "")


async def _run_once(jobs: ModelJobs, queue: JobQueue) -> Any:
    stop = asyncio.Event()
    alone = {"train_alone": jobs.functions()["train_model"]}
    task = asyncio.create_task(JobRunner(queue, alone, poll_seconds=0.05).work(stop))
    await queue.add(NewJob("train_alone:1", "train_alone", {"spec": SPEC, "by": "Asha"}))
    job = await ended(queue, "train_alone:1", seconds=60)
    stop.set()
    await task
    return job


# --- real prices ----------------------------------------------------------------------------------


class RealStore:
    """A store of real daily files, with the stocks that left. The numbers are made up here."""

    name = "bhavcopy"
    synthetic = False

    def __init__(self, stocks: int = 60, adjusted: bool = True) -> None:
        rng = np.random.default_rng(5)
        calendar = SessionCalendar(EXTRA_HOLIDAYS)
        first, last = date(2023, 1, 2), date(2025, 12, 1)
        days = pd.DatetimeIndex(
            sorted({*calendar.sessions(first, last), date(2023, 11, 12), date(2024, 11, 1)})
        )
        assert {date(2023, 11, 12), date(2024, 11, 1)} <= SPECIAL.keys()
        shape = (len(days), stocks)
        names = [f"T{i:02d}" for i in range(stocks)]
        close = pd.DataFrame(200 * np.cumprod(1 + rng.normal(0, 0.012, shape), axis=0), days, names)
        self._data = {
            "open": close * 1.001,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": pd.DataFrame(rng.uniform(1e5, 9e5, shape).round(), days, names),
        }
        for number in range(6):
            for name in self._data:
                self._data[name].iloc[350 + 30 * number :, number] = np.nan
        self._adjusted = adjusted

    def every_symbol(self) -> list[str]:
        return list(self._data["close"].columns)

    def last_session(self) -> date:
        return pd.Timestamp(self._data["close"].index[-1]).date()

    def meta(self) -> DataMeta:
        return DataMeta(
            source="a test", as_of=self.last_session(), adjusted=self._adjusted, synthetic=False
        )

    def panel(self, symbols: list[str], start: date, end: date) -> Panel:
        rows = slice(str(start), str(end))
        return {name: frame.loc[rows, symbols] for name, frame in self._data.items()}


def asked_for(**settings: Any) -> Asked:
    chosen = TrainSettings(most_stocks=30, **settings)
    return Asked(DEFAULT_SPECS[0], chosen, years=5, memory_mb=4096, real_moves=())


def test_real_training_data_holds_the_stocks_that_left_and_the_special_sessions() -> None:
    data = training_data(RealStore(), asked_for())  # type: ignore[arg-type]
    assert data.kind is DataKind.REAL
    assert data.survivorship_warning() is None
    assert len(data.delistings) > 0
    assert pd.Timestamp("2024-11-01") in data.sessions


def test_a_special_session_without_prices_does_not_count() -> None:
    priced = [date(2026, 1, 30), date(2026, 2, 2), date(2026, 11, 6)]
    days = trading_days(SessionCalendar(), pd.DatetimeIndex(priced), date(2026, 11, 8))
    assert date(2026, 2, 1) not in days
    assert days[-2:] == [date(2026, 11, 6), date(2026, 11, 8)]  # the next one is still to come


def test_prices_without_splits_are_refused() -> None:
    with pytest.raises(ValueError, match="splits"):
        training_data(RealStore(adjusted=False), asked_for())  # type: ignore[arg-type]


def test_a_large_move_needs_someone_to_check_it() -> None:
    store = RealStore()
    for name in ("open", "high", "low", "close"):
        store._data[name].iloc[400:, 59] *= 0.4
    with pytest.raises(ValueError, match="NSE:T59"):
        training_data(store, asked_for())  # type: ignore[arg-type]
    day = store._data["close"].index[400].date()
    checked = Asked(DEFAULT_SPECS[0], asked_for().settings, 5, 4096, (f"T59 {day}",))
    assert training_data(store, checked)  # type: ignore[arg-type]


def test_a_model_of_random_real_prices_is_not_approved(tmp_path: Path) -> None:
    from harness_prediction import train

    data = training_data(RealStore(), asked_for())  # type: ignore[arg-type]
    settings = TrainSettings.model_validate(FAST.model_dump() | {"most_stocks": 30})
    card = train(data, DEFAULT_SPECS[0], settings, FileModelRegistry(tmp_path), threads=2)
    passed = {check.name for check in card.checks if check.passed}
    assert {"real_data", "no_survivorship_bias", "no_lookahead"} <= passed
    assert card.status is ModelStatus.EXPERIMENTAL


def test_no_training_reaches_into_a_year_without_holidays() -> None:
    calendar = SessionCalendar(EXTRA_HOLIDAYS)
    assert first_day(calendar, date(2026, 12, 24), 2) == date(2024, 12, 24)
    assert calendar.covers(first_day(calendar, date(2026, 12, 24), 15).year)


def test_a_move_is_a_symbol_and_a_date() -> None:
    assert read_moves(["tcs 2024-03-01"]) == {("NSE:TCS", date(2024, 3, 1))}
    for wrong in ("TCS", "TCS 2024-13-01", "2024-03-01 TCS"):
        with pytest.raises(ValueError):
            LightGbmIntegration(real_moves=[wrong])
