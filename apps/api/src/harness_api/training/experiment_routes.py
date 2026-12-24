"""The routes of the Experiments screen. For an operator only, and they only read."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path
from starlette.responses import Response

from harness_api.http import json_response
from harness_api.integrations.routes import while_on
from harness_api.routes import OPERATOR, App
from harness_api.training import experiments
from harness_api.training.settings import MLFLOW

api = APIRouter(prefix="/admin/experiments", tags=["models"])
_ON = while_on(MLFLOW)
_RunId = Annotated[str, Path(pattern=r"^[0-9a-zA-Z_-]{1,64}$")]


@api.get("", response_model=experiments.ExperimentsView, dependencies=[*OPERATOR, _ON])
async def list_experiments(app: App) -> Response:
    return json_response(await experiments.experiments(app))


@api.get("/{run_id}", response_model=experiments.ExperimentDetail, dependencies=[*OPERATOR, _ON])
async def read_experiment(app: App, run_id: _RunId) -> Response:
    return json_response(await experiments.experiment(app, run_id))
