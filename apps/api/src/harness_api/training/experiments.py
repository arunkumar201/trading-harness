"""Training runs side by side, from MLflow. Our own models table says which model is in use."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal

import orjson
from harness.tools import Health, Tool
from harness_prediction.evaluate import MODEL
from harness_prediction.types import PROBABILITY_HEADS
from pydantic import BaseModel, Field

from harness_api.forecasts import Models
from harness_api.http import ApiError, dumps
from harness_api.training.mlflow_client import (
    MOST_RUNS,
    MlflowClient,
    MlflowDown,
    MlflowRefused,
    MlflowRun,
)
from harness_api.training.settings import MLFLOW, MlflowIntegration
from harness_api.training.views import Features, StageName

if TYPE_CHECKING:
    from harness_api.db import ModelRow
    from harness_api.services import Services

_KEEP_SECONDS = 24 * 3600.0
_STATES: Mapping[str, Literal["done", "failed", "running"]] = {
    "FINISHED": "done",
    "FAILED": "failed",
    "KILLED": "failed",
}
_OWN = f"comparison.{MODEL}"


class ExperimentRun(BaseModel):
    id: str
    model: str | None
    spec: str | None
    state: Literal["done", "failed", "running"] = Field(description="Of the logging, not the model")
    started_at: datetime
    is_sample: bool
    features: Features
    feature_count: int | None
    train_end: str | None = Field(description="The last session it was trained on")
    test_sessions: int | None
    brier_score: float | None = Field(description="Of the chance of a gain. Lower is better")
    rank_correlation: float | None
    net_per_period: float | None = Field(description="Return of its picks after costs")
    net_low: float | None = Field(description="Low end of its 90% range")
    stage: StageName | None = Field(description="Null when this app doesn't have the model")
    checks: int | None
    failed_checks: int | None


class ExperimentsView(BaseModel):
    experiment: str
    runs: list[ExperimentRun]
    attempts: dict[str, int] = Field(description="Different models tried for each spec")
    is_complete: bool = Field(description="False when MLflow holds more runs than are shown")
    read_at: datetime
    problem: str | None = Field(description="Why these are not the newest, if they are not")


class ExperimentDetail(BaseModel):
    run: ExperimentRun
    settings: dict[str, str]
    calibration_error: dict[str, float | None]


def client_of(services: Services, chosen: MlflowIntegration) -> MlflowClient:
    env = services.settings
    return MlflowClient(
        env.env_value("MLFLOW_TRACKING_URI") or "",
        env.env_value("MLFLOW_TRACKING_USERNAME"),
        env.env_value("MLFLOW_TRACKING_PASSWORD"),
        chosen,
        transport=services.overrides.transports.get(MLFLOW),
    )


class MlflowConnector:
    """How the server is, for the Integrations screen. It has no tools."""

    name = "mlflow"
    title = "Experiment tracking"

    def __init__(self, client: MlflowClient) -> None:
        self._client = client
        self._answered = False

    def tools(self) -> Iterable[Tool]:
        return ()

    async def status(self) -> tuple[Health, str]:
        try:
            await self._client.experiment_id()
        except MlflowRefused as error:
            return Health.NOT_CONFIGURED, str(error)
        except MlflowDown as error:
            # Nothing says yet that there is a server at all.
            if not self._answered:
                return Health.NOT_CONFIGURED, f"{error} Start it on the server, see the setup."
            return Health.DEGRADED, f"{error} Training goes on, and runs are logged later."
        self._answered = True
        return Health.OK, "Answers, and keeps every training run."

    async def close(self) -> None:
        await self._client.close()


async def experiments(app: Services) -> ExperimentsView:
    chosen = app.integrations.settings(MLFLOW, MlflowIntegration)
    key = f"mlflow:{chosen.experiment}"
    client = client_of(app, chosen)
    try:
        found = await client.runs()
    except MlflowDown as error:
        kept = await app.cache.get(key)
        if kept is None:
            raise ApiError(503, "unavailable", str(error)) from None
        return ExperimentsView.model_validate(orjson.loads(kept) | {"problem": str(error)})
    finally:
        await client.close()
    known = {row.id: row for row in await Models(app.sessions, app.audit).list()}
    runs = [_run(run, known) for run in found]
    tried = {(run.spec, run.model) for run in runs if run.spec and run.model}
    view = ExperimentsView(
        experiment=chosen.experiment,
        runs=runs,
        attempts=Counter(spec for spec, _ in tried),
        is_complete=len(runs) < MOST_RUNS,
        read_at=datetime.now(UTC),
        problem=None,
    )
    await app.cache.set(key, dumps(view), _KEEP_SECONDS)
    return view


async def experiment(app: Services, run_id: str) -> ExperimentDetail:
    client = client_of(app, app.integrations.settings(MLFLOW, MlflowIntegration))
    try:
        found = await client.run(run_id)
    except MlflowDown as error:
        raise ApiError(503, "unavailable", str(error)) from None
    finally:
        await client.close()
    if found is None:
        raise ApiError(404, "not_found", "MLflow has no run with that id.")
    known = {row.id: row for row in await Models(app.sessions, app.audit).list()}
    return ExperimentDetail(
        run=_run(found, known),
        settings={
            item.key.removeprefix("settings."): str(item.value)
            for item in found.data.params
            if item.key.startswith("settings.")
        },
        calibration_error={
            head.value: found.metric(f"heads.{head.value}.calibration_error")
            for head in PROBABILITY_HEADS
        },
    )


def _whole(value: float | str | None) -> int | None:
    try:
        return None if value is None else int(float(value))
    except ValueError:
        return None


def _run(run: MlflowRun, known: Mapping[str, ModelRow]) -> ExperimentRun:
    model_id = run.tag("model_id")
    row = known.get(model_id or "")
    checks = row.scores.get("checks") if row else None
    return ExperimentRun(
        id=run.info.run_id,
        model=model_id,
        spec=run.tag("spec"),
        state=_STATES.get(run.info.status, "running"),
        started_at=datetime.fromtimestamp(run.info.start_time / 1000, UTC),
        # Anything that doesn't say that its prices are real counts as made up.
        is_sample=run.tag("data_kind") != "real",
        features="core+alpha158" if run.param("settings.features") == "core+alpha158" else "core",
        feature_count=_whole(run.param("features")),
        train_end=run.param("train_end"),
        test_sessions=_whole(run.metric("test_sessions")),
        brier_score=run.metric(f"{_OWN}.brier_score"),
        rank_correlation=run.metric(f"{_OWN}.rank_correlation.mean"),
        net_per_period=run.metric(f"{_OWN}.net_per_period.mean"),
        net_low=run.metric(f"{_OWN}.net_per_period.low"),
        stage=row.stage if row else None,  # type: ignore[arg-type]  # a Stage
        checks=checks,
        failed_checks=len(row.scores.get("failed_checks", [])) if row else None,
    )
