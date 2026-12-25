"""A person's goals and the reports of their runs. The worker does the runs."""

from __future__ import annotations

from fastapi import APIRouter
from starlette.responses import Response

from harness_api import schemas
from harness_api.http import json_response
from harness_api.routes import CONFLICT, TRADER, VIEWER, App, Id, api_dependencies, api_errors

api = APIRouter(
    prefix="/api/v1/goals", responses=api_errors, dependencies=api_dependencies, tags=["goals"]
)


@api.get("", response_model=schemas.GoalList, dependencies=[VIEWER])
async def goals(app: App) -> Response:
    return json_response(await app.goals.view())


@api.post(
    "", status_code=201, response_model=schemas.GoalList, responses=CONFLICT, dependencies=[TRADER]
)
async def create_goal(app: App, body: schemas.GoalRequest) -> Response:
    await app.goals.create(body.text, body.at, body.weekdays, body.ends_on)
    return json_response(await app.goals.view(), 201)


@api.put("/{goal_id}", response_model=schemas.GoalList, responses=CONFLICT, dependencies=[TRADER])
async def edit_goal(app: App, goal_id: Id, body: schemas.GoalRequest) -> Response:
    await app.goals.edit(goal_id, body.text, body.at, body.weekdays, body.ends_on)
    return json_response(await app.goals.view())


@api.patch("/{goal_id}", response_model=schemas.GoalList, responses=CONFLICT, dependencies=[TRADER])
async def pause_goal(app: App, goal_id: Id, body: schemas.PauseGoalRequest) -> Response:
    """Pause it or take it up again."""
    await app.goals.pause(goal_id, body.paused)
    return json_response(await app.goals.view())


@api.delete("/{goal_id}", response_model=schemas.GoalList, dependencies=[TRADER])
async def delete_goal(app: App, goal_id: Id) -> Response:
    """With its reports."""
    await app.goals.delete(goal_id)
    return json_response(await app.goals.view())


@api.post(
    "/{goal_id}/runs",
    status_code=202,
    response_model=schemas.GoalRunList,
    responses=CONFLICT,
    dependencies=[TRADER],
)
async def run_goal(app: App, goal_id: Id) -> Response:
    """One more run now. The answer lists it as waiting."""
    await app.limits.chat()
    await app.goals.run_now(goal_id)
    return json_response(await app.goals.runs(goal_id), 202)


@api.get("/{goal_id}/runs", response_model=schemas.GoalRunList, dependencies=[VIEWER])
async def goal_runs(app: App, goal_id: Id) -> Response:
    """The newest 100, without their reports."""
    return json_response(await app.goals.runs(goal_id))


@api.get("/{goal_id}/runs/{run_id}", response_model=schemas.GoalReport, dependencies=[VIEWER])
async def goal_report(app: App, goal_id: Id, run_id: Id) -> Response:
    return json_response(await app.goals.run(goal_id, run_id))
