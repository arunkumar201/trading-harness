"""Experiment tracking with a stand-in for the MLflow server."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest
from api_support import Client, Connect, make_provider
from harness.tools import Health
from harness_api.audit import Audit
from harness_api.forecasts import Models
from harness_api.training.experiments import MlflowConnector
from harness_api.training.mlflow_client import MlflowClient
from harness_api.training.mlflow_jobs import MlflowJobs, Server, send
from harness_api.training.settings import MlflowIntegration
from harness_api.worker.queue import JobQueue, JobStatus, NewJob
from harness_api.worker.runner import JobRunner
from harness_prediction import DEFAULT_SPECS, FileModelRegistry, TrainSettings, train
from harness_prediction.models import LightGbmSettings
from harness_prediction.sample import sample_market
from job_support import ended, until

ADDRESS = "http://mlflow.inside.test:5000"
PASSWORD = "nobody-may-see-this"  # pragma: allowlist secret
URL = "/api/v1/admin/experiments"


def a_run(run_id: str, model: str, net: float, start: int, kind: str = "sample") -> dict[str, Any]:
    metrics = {
        "comparison.lightgbm.brier_score": 0.24,
        "comparison.lightgbm.net_per_period.mean": net,
        "comparison.lightgbm.net_per_period.low": net - 0.01,
        "heads.prob_positive.calibration_error": 0.02,
        "test_sessions": 300,
    }
    params = {"features": "50", "settings.features": "core", "settings.seed": "7"}
    tags = {"model_id": model, "spec": DEFAULT_SPECS[0].key, "data_kind": kind}
    return {
        "info": {"run_id": run_id, "status": "FINISHED", "start_time": start},
        "data": {
            name: [{"key": key, "value": value} for key, value in values.items()]
            for name, values in (("metrics", metrics), ("params", params), ("tags", tags))
        },
    }


class FakeMlflow(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.runs = [a_run("b" * 32, "m2", 0.004, 2000), a_run("a" * 32, "m1", 0.001, 1000)]
        self.mode = "up"
        self.signed_in = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if self.mode == "down":
            raise httpx.ConnectError(f"no route to {ADDRESS}", request=request)
        if self.mode == "refuses":
            return httpx.Response(401, text="who are you")
        if self.mode == "wrong name":  # as MLflow 3.19 says it
            text = "Invalid Host header - possible DNS rebinding attack detected"
            return httpx.Response(403, text=text)
        if self.mode == "odd":
            return httpx.Response(200, text="<html>something else</html>")
        self.signed_in += "authorization" in request.headers
        path = request.url.path.removeprefix("/api/2.0/mlflow/")
        if path == "experiments/get-by-name":
            if request.url.params["experiment_name"] != "forecast-models":
                return httpx.Response(404, json={"error_code": "RESOURCE_DOES_NOT_EXIST"})
            return httpx.Response(200, json={"experiment": {"experiment_id": "4"}})
        if path == "runs/search":
            assert json.loads(request.content)["experiment_ids"] == ["4"]
            return httpx.Response(200, json={"runs": self.runs})
        found = [r for r in self.runs if r["info"]["run_id"] == request.url.params["run_id"]]
        if not found:
            return httpx.Response(404, json={"error_code": "RESOURCE_DOES_NOT_EXIST"})
        return httpx.Response(200, json={"run": found[0]})


async def turned_on(client: Client, server: FakeMlflow) -> dict[str, Any]:
    client.services.overrides.transports = {"mlflow": server}
    change = {"revision": 0, "enabled": True}
    reply = await client.patch("/api/v1/integrations/mlflow", json=change)
    assert reply.status_code == 200, reply.text
    found: dict[str, Any] = reply.json()
    return found


def settings() -> dict[str, Any]:
    values = {
        "MLFLOW_TRACKING_URI": ADDRESS,
        "MLFLOW_TRACKING_USERNAME": "harness",
        "MLFLOW_TRACKING_PASSWORD": PASSWORD,
    }
    return {"integration_env": values}


async def test_the_runs_come_from_mlflow_and_the_last_answer_outlives_it(connect: Connect) -> None:
    server = FakeMlflow()
    async with connect(**settings()) as client:
        assert (await client.get(URL)).json()["error"]["code"] == "integration_off"
        await turned_on(client, server)
        view = (await client.get(URL)).json()
        assert [run["model"] for run in view["runs"]] == ["m2", "m1"]
        assert view["attempts"] == {DEFAULT_SPECS[0].key: 2} and view["problem"] is None
        assert view["runs"][0]["stage"] is None  # MLflow doesn't say what a model is used for
        assert view["runs"][0]["is_sample"] is True and server.signed_in > 0

        detail = (await client.get(f"{URL}/{'a' * 32}")).json()
        assert detail["settings"] == {"features": "core", "seed": "7"}
        assert detail["calibration_error"]["prob_positive"] == 0.02
        assert (await client.get(f"{URL}/{'c' * 32}")).status_code == 404

        server.mode = "down"
        old = (await client.get(URL)).json()
        assert old["runs"] == view["runs"] and "doesn't answer" in old["problem"]
        gone = await client.get(f"{URL}/{'a' * 32}")
        assert gone.status_code == 503
        everything = json.dumps([view, detail, old]) + gone.text
        everything += (await client.get("/api/v1/integrations")).text
        assert PASSWORD not in everything and "mlflow.inside" not in everything


async def test_without_an_address_it_needs_setup(connect: Connect) -> None:
    async with connect() as client:
        assert (await turned_on(client, FakeMlflow()))["enabled"] is True
        assert client.services.integrations.state("mlflow") == "needs_setup"
        assert (await client.get(URL)).status_code == 409


async def test_it_needs_setup_until_the_server_has_answered_once() -> None:
    server = FakeMlflow()
    chosen = MlflowIntegration()
    connector = MlflowConnector(MlflowClient(ADDRESS, None, None, chosen, transport=server))
    for mode in ("down", "refuses", "odd", "wrong name"):
        server.mode = mode
        health, detail = await connector.status()
        assert health is Health.NOT_CONFIGURED and "inside" not in detail
        assert ("--allowed-hosts" in detail) is (mode == "wrong name")
    server.mode = "up"
    assert (await connector.status())[0] is Health.OK
    server.mode = "down"
    assert (await connector.status())[0] is Health.DEGRADED
    await connector.close()


async def test_a_server_that_is_down_only_makes_the_job_wait(
    client: Client, tmp_path: Path
) -> None:
    services = client.services
    queue = JobQueue(services.sessions)
    models = Models(services.sessions, Audit("test"))
    card, digest = _trained(tmp_path)
    await models.add(card, digest, "Asha")
    nowhere = Server("http://127.0.0.1:9", None, None, "forecast-models")
    jobs = MlflowJobs(queue, models, partial(make_provider), tmp_path, lambda: nowhere)
    stop = asyncio.Event()
    task = asyncio.create_task(JobRunner(queue, jobs.functions(), poll_seconds=0.05).work(stop))
    try:
        await queue.add(NewJob("mlflow_sync:now", "mlflow_sync"))
        assert (await ended(queue, "mlflow_sync:now")).progress == {"queued": 1}
        (job,) = await queue.newest(["mlflow_log"], 5)
        key = job.key
        assert key.endswith(f":{card.model_id}") and len(key) <= 64

        async def waits() -> bool:
            job = await queue.get(key)
            return job is not None and job.status is JobStatus.QUEUED and job.error is not None

        await until(waits, seconds=90)
        found = await queue.get(key)
        assert found is not None
        job = found
        assert "127.0.0.1" not in (job.error or "") and job.attempts == 0
        assert (await models.get(card.model_id)) is not None
    finally:
        stop.set()
        await task


async def test_another_experiment_gets_the_models_from_before(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[str] = []

    class Here:  # in place of a process of its own with MLflow's client
        def __init__(self, factory: Any) -> None: ...

        async def run(self, seconds: float, work: Any, *what: Any) -> bool:
            assert work is send
            sent.append(what[1].experiment)
            return True

        def stop(self) -> None: ...

    monkeypatch.setattr("harness_api.training.mlflow_jobs.Worker", Here)
    services = client.services
    queue = JobQueue(services.sessions)
    models = Models(services.sessions, Audit("test"))
    card, digest = _trained(tmp_path)
    await models.add(card, digest, "Asha")
    chosen = ["first"]
    jobs = MlflowJobs(
        queue,
        models,
        partial(make_provider),
        tmp_path,
        lambda: Server(ADDRESS, None, None, chosen[0]),
    )
    now = datetime(2026, 12, 24, 9, tzinfo=UTC)
    stop = asyncio.Event()
    task = asyncio.create_task(JobRunner(queue, jobs.functions(), poll_seconds=0.05).work(stop))
    try:
        for name in ("first", "second"):
            chosen[0] = name
            (sync,) = jobs.plan(now)
            assert await queue.add(sync)  # a new name is not kept waiting for the next hour
            assert (await ended(queue, sync.key)).progress == {"queued": 1}
            job = (await queue.newest(["mlflow_log"], 1))[0]
            assert (await ended(queue, job.key)).progress == {"new": True}
        await queue.add(NewJob("late", "mlflow_log", {"model": card.model_id, "experiment": "old"}))
        assert "skipped" in (await ended(queue, "late")).progress
        assert sent == ["first", "second"]
    finally:
        stop.set()
        await task


def test_a_model_reaches_mlflow_exactly_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mlflow = pytest.importorskip("mlflow")
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")
    for name in ("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "MLFLOW_HTTP_REQUEST_TIMEOUT"):
        monkeypatch.setenv(name, "1")  # put back afterwards
    card, _ = _trained(tmp_path)
    here = Server((tmp_path / "runs").as_uri(), None, None, "forecast-models")
    assert send(tmp_path, here, card.model_id) is True
    assert send(tmp_path, here, card.model_id) is False
    client = mlflow.MlflowClient(tracking_uri=here.address)
    found = client.search_runs([client.get_experiment_by_name("forecast-models").experiment_id])
    assert [run.data.tags["model_id"] for run in found] == [card.model_id]
    # The names that the Experiments screen reads.
    assert "comparison.lightgbm.brier_score" in found[0].data.metrics
    assert "heads.prob_positive.calibration_error" in found[0].data.metrics
    assert found[0].data.params["settings.features"] == "core"


def _trained(folder: Path) -> Any:
    fast = TrainSettings(
        min_train_sessions=150,
        test_sessions=60,
        calibration_blocks=2,
        lightgbm=LightGbmSettings(trees=3),
        bootstrap_rounds=100,
    )
    files = FileModelRegistry(folder / "models")
    data = sample_market(stocks=15, sessions=300)
    card = train(data, DEFAULT_SPECS[0], fast, files, threads=2)
    return card, files.digest(card.model_id)
