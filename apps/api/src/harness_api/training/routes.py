"""The routes of the Models screen. For an operator only: every customer gets the same models."""

from __future__ import annotations

from fastapi import APIRouter
from starlette.responses import Response

from harness_api.http import json_response
from harness_api.integrations.routes import while_on
from harness_api.routes import FRESH, OPERATOR, App, Id
from harness_api.training import views
from harness_api.training.settings import LIGHTGBM

api = APIRouter(prefix="/admin/models", tags=["models"])
_ON = while_on(LIGHTGBM)


@api.get("", response_model=views.ModelsView, dependencies=[*OPERATOR, _ON])
async def list_models(app: App) -> Response:
    return json_response(await views.models_view(app))


@api.get("/{model_id}", response_model=views.ModelDetail, dependencies=[*OPERATOR, _ON])
async def read_model(app: App, model_id: Id) -> Response:
    return json_response(await views.detail(app, model_id))


@api.post(
    "/trainings",
    response_model=views.Training,
    status_code=202,
    dependencies=[*OPERATOR, FRESH, _ON],
)
async def train_model(app: App, body: views.TrainRequest) -> Response:
    return json_response(await views.start(app, body), 202)


@api.post(
    "/trainings/{training_id}/cancel",
    response_model=views.Training,
    dependencies=[*OPERATOR, FRESH, _ON],
)
async def cancel_training(app: App, training_id: Id) -> Response:
    return json_response(await views.cancel(app, training_id))


@api.post(
    "/{model_id}/stage",
    response_model=views.ModelDetail,
    status_code=202,
    dependencies=[*OPERATOR, FRESH, _ON],
)
async def move_model(app: App, model_id: Id, body: views.StageRequest) -> Response:
    """Queues the change. The worker makes it and writes it to the audit log."""
    return json_response(await views.move(app, model_id, body), 202)
