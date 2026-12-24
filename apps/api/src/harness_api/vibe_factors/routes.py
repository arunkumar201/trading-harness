"""The factor lab over HTTP."""

from __future__ import annotations

from fastapi import APIRouter
from starlette.responses import Response

from harness_api.http import json_response
from harness_api.integrations.routes import while_on
from harness_api.routes import TRADER, VIEWER, App, Id
from harness_api.vibe_factors.runs import FactorLab, FactorList, FactorRun, FactorRuns, FactorSpec
from harness_api.vibe_factors.settings import ID

router = APIRouter(tags=["factors"])
_READ = [VIEWER, while_on(ID)]
_WRITE = [TRADER, while_on(ID)]


@router.get("/factors", response_model=FactorList, dependencies=_READ)
async def factors(app: App) -> Response:
    return json_response(await FactorLab(app).choices())


@router.get("/factor-runs", response_model=FactorRuns, dependencies=_READ)
async def factor_runs(app: App) -> Response:
    return json_response(await FactorLab(app).recent())


@router.post("/factor-runs", response_model=FactorRun, status_code=202, dependencies=_WRITE)
async def start_factor_run(app: App, body: FactorSpec) -> Response:
    return json_response(await FactorLab(app).start(body), 202)


@router.get("/factor-runs/{run_id}", response_model=FactorRun, dependencies=_READ)
async def factor_run(app: App, run_id: Id) -> Response:
    return json_response(await FactorLab(app).get(run_id))


@router.post("/factor-runs/{run_id}/cancel", response_model=FactorRun, dependencies=_WRITE)
async def cancel_factor_run(app: App, run_id: Id) -> Response:
    return json_response(await FactorLab(app).cancel(run_id))
