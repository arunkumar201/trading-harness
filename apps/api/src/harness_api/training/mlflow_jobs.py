"""Sends each trained model to MLflow, once.

    mlflow_log:<mark>:<model id>   one model, tried again until the server has taken it
    mlflow_sync:<hour>:<mark>      queues the models that this experiment doesn't have yet
    mlflow_sync:<model id>         the same, right after a training

``mark`` stands for the name of the experiment. An operator can choose another one, and it then gets
the models from before too.

The model is saved and registered before. So a server that is down costs nothing but the wait.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable, Mapping
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import structlog
from harness_prediction import FileModelRegistry
from harness_prediction.tracking import MlflowTracker, TrackingError

from harness_api.backtests import ProviderFactory, Worker
from harness_api.forecasts import Models
from harness_api.training.jobs import SYNC
from harness_api.worker.queue import JobQueue, JobStatus, NewJob
from harness_api.worker.runner import JobFunction, NotYet, Run

log = structlog.get_logger("harness_api.training.mlflow")

LOG = "mlflow_log"
_SECONDS = 300.0
_LOOK_AGAIN = timedelta(minutes=2)


@dataclass(frozen=True, slots=True)
class Server:
    address: str = field(repr=False)
    user: str | None = field(repr=False)
    password: str | None = field(repr=False)
    experiment: str


def _mark(experiment: str) -> str:
    """Short, because a job's key has 64 characters at most and a model's id takes up to 44."""
    return hashlib.sha256(experiment.encode()).hexdigest()[:8]


def send(folder: Path, server: Server, model_id: str) -> bool:
    """Runs in a process of its own: MLflow's client reads its password from the environment, and
    can hang. False when the server had this model already."""
    for name, value in (
        ("MLFLOW_TRACKING_USERNAME", server.user),
        ("MLFLOW_TRACKING_PASSWORD", server.password),
        ("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "1"),  # the queue tries again
        ("MLFLOW_HTTP_REQUEST_TIMEOUT", "20"),
        ("MLFLOW_SUPPRESS_PRINTING_URL_TO_STDOUT", "true"),  # its address stays out of our log
        ("MLFLOW_DISABLE_AGENT_HINT", "1"),  # advice for coding tools
    ):
        if value:
            os.environ[name] = value
    card, files = FileModelRegistry(folder / "models").load(model_id)
    return MlflowTracker(server.address, server.experiment).log_once(card, files)


class MlflowJobs:
    def __init__(
        self,
        queue: JobQueue,
        models: Models,
        factory: ProviderFactory,
        folder: Path,
        server: Callable[[], Server],
    ) -> None:
        self._queue = queue
        self._models = models
        self._factory = factory
        self._folder = folder
        self._server = server

    def functions(self) -> Mapping[str, JobFunction]:
        return {LOG: self._log, SYNC: self._sync}

    def plan(self, now: datetime) -> list[NewJob]:
        return [NewJob(f"{SYNC}:{now:%Y-%m-%dT%H}:{_mark(self._server().experiment)}", SYNC)]

    async def _log(self, run: Run) -> None:
        server = self._server()
        if run.payload.get("experiment", server.experiment) != server.experiment:
            await run.save({"skipped": "Another experiment was chosen since."})
            return
        worker = Worker(self._factory)
        try:
            new = await worker.run(_SECONDS, send, self._folder, server, run.payload["model"])
        except (TrackingError, TimeoutError, BrokenProcessPool) as error:
            # Without its text, which can hold the server's address.
            log.warning("model_not_tracked", model=run.payload["model"], error=type(error).__name__)
            raise NotYet("MLflow has not taken this run yet.", _LOOK_AGAIN) from None
        finally:
            worker.stop()
        await run.save({"new": new})

    async def _sync(self, run: Run) -> None:
        queued = 0
        experiment = self._server().experiment
        for model in await self._models.list():
            key = f"{LOG}:{_mark(experiment)}:{model.id}"
            if await self._queue.add(
                NewJob(key, LOG, {"model": model.id, "experiment": experiment})
            ):
                queued += 1
                continue
            job = await self._queue.get(key)
            # Turned off half way through, or its files were away.
            if job and job.status in (JobStatus.CANCELLED, JobStatus.FAILED):
                queued += await self._queue.restart(key)
        await run.save({"queued": queued})
