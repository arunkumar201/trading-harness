"""What an admin sees of the models: how each was tested, and never a forecast."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import TYPE_CHECKING, Any, Literal

from harness.tools import ToolError
from harness_prediction.evaluate import MAX_CALIBRATION_ERROR, MODEL
from harness_prediction.types import PROBABILITY_HEADS
from pydantic import BaseModel, ConfigDict, Field

from harness_api.context import caller
from harness_api.db import ModelRow
from harness_api.forecasts import Models, Stage
from harness_api.http import ApiError
from harness_api.training.jobs import SPECS, STAGE, TRAIN, WHO_ASKED
from harness_api.training.settings import QLIB
from harness_api.worker.queue import Job, JobQueue, JobStatus, NewJob

if TYPE_CHECKING:
    from harness_api.services import Services

Features = Literal["core", "core+alpha158"]
StageName = Literal["candidate", "shadow", "active", "retired"]
JobState = Literal["queued", "running", "done", "failed", "cancelled"]
_JOBS_SHOWN = 30
_MOST_WAITING = 4
_ACTIVE = (JobStatus.QUEUED, JobStatus.RUNNING)


class ScoreRange(BaseModel):
    mean: float | None
    low: float | None = Field(description="Low end of the 90% range. Null with too few sessions")
    high: float | None


class TrainedModel(BaseModel):
    id: str
    spec: str
    horizon: int = Field(description="Sessions from the forecast to the exit")
    features: Features
    is_sample: bool = Field(description="Trained on made-up prices: it proves nothing")
    approved: bool = Field(description="Passed every check on real prices")
    stage: StageName
    stage_by: str
    stage_reason: str
    stage_at: datetime
    created_at: datetime
    train_start: date
    train_end: date
    test_sessions: int | None
    checks: int | None = Field(description="How many there were. Null for an older model")
    failed_checks: list[str]
    rank_correlation: ScoreRange | None = Field(description="Of its forecasts with what happened")
    net_per_period: ScoreRange | None = Field(description="Of its picks after costs, a fraction")
    moving_to: StageName | None = Field(description="A change that the worker hasn't made yet")


class Training(BaseModel):
    id: str
    spec: str
    horizon: int
    features: Features
    state: JobState
    by: str
    asked_at: datetime
    updated_at: datetime
    cancel_requested: bool
    error: str | None
    model: str | None = Field(description="What came out of it")
    is_new: bool | None = Field(description="False when the same model was there already")


class StageChange(BaseModel):
    model: str
    stage: StageName
    state: JobState
    by: str
    asked_at: datetime
    error: str | None


class TrainingPrices(BaseModel):
    ready: bool
    is_sample: bool
    source: str
    as_of: date | None
    detail: str


class Trainable(BaseModel):
    spec: str
    horizon: int
    target: float
    loss: float


class ModelsView(BaseModel):
    models: list[TrainedModel]
    trainings: list[Training]
    stage_changes: list[StageChange]
    prices: TrainingPrices
    specs: list[Trainable] = Field(description="The forecasts a model can be trained for")


class ModelCheck(BaseModel):
    name: str
    passed: bool
    detail: str


class ModelCompared(BaseModel):
    """The model or a simple rule, on the same test sessions."""

    name: str
    is_model: bool
    brier_score: float | None = Field(description="Of the chance of a gain. Lower is better")
    log_loss: float | None
    rank_correlation: ScoreRange | None
    net_per_period: ScoreRange | None


class TestedGroup(BaseModel):
    forecast: float
    actual: float
    count: int
    low: float | None
    high: float | None


class HeadCalibration(BaseModel):
    head: Literal["prob_positive", "prob_target", "prob_loss"]
    error: float | None
    limit: float
    groups: list[TestedGroup]


class ModelTestPeriod(BaseModel):
    test_start: date
    test_end: date
    test_forecasts: int
    rank_correlation: float | None
    net_per_period: float | None


class FeatureChallenge(BaseModel):
    """The larger set of features against our own, on the same sessions."""

    sessions: int
    challenger_net: float | None
    core_net: float | None
    net_gain: ScoreRange


class ModelReport(BaseModel):
    data_source: str
    instruments: int
    rows: int
    feature_count: int
    most_stocks: int | None
    checks: list[ModelCheck]
    compared: list[ModelCompared]
    calibration: list[HeadCalibration]
    periods: list[ModelTestPeriod]
    annual_net_return: float | None = Field(description="Of its picks in the tests, after costs")
    max_drawdown: float | None
    challenge: FeatureChallenge | None


class ModelDetail(BaseModel):
    model: TrainedModel
    report: ModelReport | None = Field(description="Null for a model from before it was kept")


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TrainRequest(_Body):
    spec: str = Field(max_length=40, description="One of `specs`")
    features: Features = "core"


class StageRequest(_Body):
    stage: Literal["shadow", "active", "retired"]
    reason: str = Field(min_length=3, max_length=300)


# --- reading -----------------------------------------------------------------------------------


async def models_view(app: Services) -> ModelsView:
    queue = JobQueue(app.sessions)
    rows, trainings, changes, prices = await asyncio.gather(
        Models(app.sessions, app.audit).list(),
        queue.newest([TRAIN], _JOBS_SHOWN),
        queue.newest([STAGE], _JOBS_SHOWN),
        price_source(app),
    )
    moving = _moving(changes)
    return ModelsView(
        models=[_model(row, moving) for row in reversed(rows)],
        trainings=[training(job) for job in trainings],
        stage_changes=[_change(job) for job in changes],
        prices=prices,
        specs=[
            Trainable(spec=key, horizon=s.horizon, target=s.target, loss=s.loss)
            for key, s in SPECS.items()
        ],
    )


async def detail(app: Services, model_id: str) -> ModelDetail:
    models = Models(app.sessions, app.audit)
    row = await _found(models, model_id)
    card = await models.card(model_id)
    changes = await JobQueue(app.sessions).newest([STAGE], _JOBS_SHOWN)
    return ModelDetail(model=_model(row, _moving(changes)), report=_report(card) if card else None)


async def price_source(app: Services) -> TrainingPrices:
    def look() -> TrainingPrices:
        provider = app.provider
        try:
            meta = provider.meta()
        except ToolError as error:
            return TrainingPrices(
                ready=False, is_sample=provider.synthetic, source="", as_of=None, detail=str(error)
            )
        detail = ""
        if provider.synthetic:
            detail = (
                "The app runs on made-up prices. A model of them shows how training works. It can "
                "never be promoted."
            )
        elif meta.as_of is None:
            detail = "No daily prices loaded yet. Load past days in the Data panel."
        elif not meta.adjusted:
            detail = "No splits and bonuses are loaded. A model can't be trained without them."
        return TrainingPrices(
            ready=meta.adjusted and meta.as_of is not None,
            is_sample=provider.synthetic,
            source=meta.source,
            as_of=meta.as_of,
            detail=detail,
        )

    return await asyncio.to_thread(look)


async def _found(models: Models, model_id: str) -> ModelRow:
    row = await models.get(model_id)
    if row is None:
        raise ApiError(404, "not_found", "There is no model with that id.")
    return row


def _moving(changes: Sequence[Job]) -> Mapping[str, StageName]:
    return {job.payload["model"]: job.payload["stage"] for job in changes if job.status in _ACTIVE}


def _range(found: Mapping[str, Any] | None) -> ScoreRange | None:
    return None if found is None else ScoreRange.model_validate(dict(found))


def _model(row: ModelRow, moving: Mapping[str, StageName]) -> TrainedModel:
    own = (row.scores.get("comparison") or {}).get(MODEL, {})
    return TrainedModel(
        id=row.id,
        spec=row.spec,
        horizon=row.horizon,
        features=row.scores.get("features", "core"),
        is_sample=row.is_sample,
        approved=row.approved,
        stage=Stage(row.stage).value,
        stage_by=row.stage_by,
        stage_reason=row.stage_reason,
        stage_at=row.stage_at,
        created_at=row.created_at,
        train_start=row.train_start,
        train_end=row.train_end,
        test_sessions=row.scores.get("test_sessions"),
        checks=row.scores.get("checks"),
        failed_checks=row.scores.get("failed_checks", []),
        rank_correlation=_range(own.get("rank_correlation")),
        net_per_period=_range(own.get("net_per_period")),
        moving_to=moving.get(row.id),
    )


def _report(card: Mapping[str, Any]) -> ModelReport:
    report, settings = card["report"], card["settings"]
    portfolio, challenge = report["portfolio"], report.get("challenge")
    return ModelReport(
        data_source=card["data_source"],
        instruments=card["instruments"],
        rows=card["rows"],
        feature_count=len(card["feature_names"]),
        most_stocks=settings.get("most_stocks"),
        checks=[ModelCheck.model_validate(check) for check in card["checks"]],
        compared=[
            ModelCompared(name=name, is_model=name == MODEL, **scores)
            for name, scores in report["comparison"].items()
        ],
        calibration=[
            HeadCalibration(
                head=head.value,  # type: ignore[arg-type]  # these three are all there are
                error=report["heads"][head.value]["calibration_error"],
                limit=MAX_CALIBRATION_ERROR,
                groups=report["heads"][head.value]["reliability"],
            )
            for head in PROBABILITY_HEADS
        ],
        periods=report["periods"],
        annual_net_return=portfolio["annual_net_return"],
        max_drawdown=portfolio["max_drawdown"],
        challenge=challenge
        and FeatureChallenge(
            sessions=challenge["sessions"],
            challenger_net=challenge["net_per_period"]["challenger"],
            core_net=challenge["net_per_period"]["core"],
            net_gain=challenge["net_gain"],
        ),
    )


def training(job: Job) -> Training:
    spec = SPECS.get(job.payload["spec"])
    return Training(
        id=job.key.removeprefix(f"{TRAIN}:"),
        spec=job.payload["spec"],
        horizon=spec.horizon if spec else 0,
        features=job.payload.get("features", "core"),
        state=job.status.value,
        by=job.payload["by"],
        asked_at=job.created_at,
        updated_at=job.updated_at,
        cancel_requested=job.cancel_requested,
        error=job.error,
        model=job.progress.get("model"),
        is_new=job.progress.get("new"),
    )


def _change(job: Job) -> StageChange:
    return StageChange(
        model=job.payload["model"],
        stage=job.payload["stage"],
        state=job.status.value,
        by=job.payload["by"],
        asked_at=job.created_at,
        error=job.error,
    )


# --- changing ----------------------------------------------------------------------------------


def _asked_by() -> dict[str, Any]:
    """``by`` for the screen: the owner's own login has no name. ``caller`` for the activity log,
    where the worker then writes who asked and not that the app did it."""
    who = caller()
    name = who.user or ("the owner" if who.kind == "session" else who.kind)
    known = {field: getattr(who, field) for field in WHO_ASKED}
    return {"by": name[:64], "caller": known}


async def start(app: Services, asked: TrainRequest) -> Training:
    if asked.spec not in SPECS:
        raise ApiError(422, "invalid_request", "No model can be trained for that forecast.")
    if asked.features != "core" and not app.integrations.is_on(QLIB):
        raise ApiError(409, "integration_off", "Turn on the Qlib Alpha158 inputs first.")
    prices = await price_source(app)
    if not prices.ready:
        raise ApiError(409, "conflict", prices.detail)
    queue = JobQueue(app.sessions)
    waiting = [j for j in await queue.newest([TRAIN], _JOBS_SHOWN) if j.status in _ACTIVE]
    same = (asked.spec, asked.features)
    if any((j.payload["spec"], j.payload.get("features", "core")) == same for j in waiting):
        raise ApiError(409, "conflict", "This training is waiting or running already.")
    if len(waiting) >= _MOST_WAITING:
        raise ApiError(409, "conflict", "Enough trainings are waiting. Cancel one, or wait.")
    key = f"{TRAIN}:{uuid.uuid4().hex}"
    await queue.add(NewJob(key, TRAIN, {**asked.model_dump(), **_asked_by()}))
    job = await queue.get(key)
    assert job is not None  # noqa: S101 - it was just added, and jobs are never deleted
    return training(job)


async def cancel(app: Services, training_id: str) -> Training:
    queue = JobQueue(app.sessions)
    job = await queue.get(f"{TRAIN}:{training_id}")
    if job is None:
        raise ApiError(404, "not_found", "There is no training with that id.")
    if job.status not in _ACTIVE:
        raise ApiError(409, "conflict", "This training has already ended.")
    job = await queue.cancel(job.key) or job
    return training(job)


async def move(app: Services, model_id: str, asked: StageRequest) -> ModelDetail:
    """Asks the worker, which checks everything again. Here only what an admin should hear now."""
    row = await _found(Models(app.sessions, app.audit), model_id)
    if row.stage == Stage.RETIRED:
        raise ApiError(409, "conflict", "This model is retired. Train a new one instead.")
    if row.stage == asked.stage:
        raise ApiError(409, "conflict", "The model is used that way already.")
    if asked.stage == "active" and not row.approved:
        raise ApiError(409, "conflict", "This model has not passed every check of its tests.")
    queue = JobQueue(app.sessions)
    if model_id in _moving(await queue.newest([STAGE], _JOBS_SHOWN)):
        raise ApiError(409, "conflict", "Another change of this model is on its way.")
    await queue.add(
        NewJob(
            f"{STAGE}:{uuid.uuid4().hex}",
            STAGE,
            {"model": model_id, "stage": asked.stage, "reason": asked.reason, **_asked_by()},
        )
    )
    return await detail(app, model_id)
