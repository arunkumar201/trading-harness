"""Research as it runs, what may be started, and what the AI costs."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from harness_research.agents import SPECIALISTS
from harness_research.types import Depth, RunRecord
from pydantic import BaseModel
from starlette.responses import Response

from harness_api.ai.caps import SWITCHES, Feature
from harness_api.ai.ledger import MICROS
from harness_api.billing import Meter
from harness_api.chat.service import encode
from harness_api.context import Role
from harness_api.http import ApiError, json_response
from harness_api.integrations.catalogue import catalogue
from harness_api.routes import (
    ADMIN,
    VIEWER,
    App,
    Id,
    Who,
    api_dependencies,
    api_errors,
    event_stream,
)
from harness_api.services import Services

api = APIRouter(prefix="/api/v1", responses=api_errors, dependencies=api_dependencies)

_LOOK_SECONDS = 0.7
_QUIET_LOOKS = 20  # then a comment line keeps proxies from closing the stream


class DepthOption(BaseModel):
    depth: Depth
    open: bool
    reason: str | None
    """Why it can't be started now."""
    max_cost_usd: float
    """The most that one run can cost. 0 without a model."""
    rounds: int
    runs_per_day: int


class ResearchOptions(BaseModel):
    model: str | None
    """None: reports list facts and analyse nothing."""
    depths: list[DepthOption]


class UsageRow(BaseModel):
    day: str
    owner: str
    name: str
    feature: Feature
    calls: int
    failed: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


class FeatureUse(BaseModel):
    feature: Feature
    integration: str
    title: str
    state: str
    month_usd: float
    monthly_cap_usd: float
    daily_cap_usd_per_person: float


class AiUsage(BaseModel):
    model: str | None
    input_usd_per_million: float
    output_usd_per_million: float
    days: int
    features: list[FeatureUse]
    rows: list[UsageRow]
    """By day in UTC, person and feature, newest first."""
    budget_used_usd: float
    budget_usd: float | None
    """Of this month, for all of the AI together: the ``ai_cost`` of the plan. None: no limit."""


class ResearchStep(BaseModel):
    """The ``step`` event."""

    id: int
    step: str
    state: Literal["working", "done", "failed"]
    detail: str
    at: datetime


class ResearchRunState(BaseModel):
    """The ``run`` event: first, and at each change. After an end status the stream closes."""

    run_id: str
    symbol: str
    question: str
    depth: Depth
    status: Literal["queued", "running", "done", "failed", "cancelled"]
    error: str | None
    created_at: datetime
    updated_at: datetime
    steps: list[str]
    """The steps that a run of this depth takes, in order."""


_STEPS = [*(s.name for s in SPECIALISTS), "review"]
_DEBATE = ["bull", "bear", "risk_review"]


@api.get(
    "/research/options",
    response_model=ResearchOptions,
    tags=["research"],
    dependencies=[VIEWER],
)
async def research_options(app: App) -> Response:
    """What may be started now, and the most it can cost."""
    service = app.research.service
    depths: tuple[Depth, ...] = ("standard", "committee")
    found = []
    for depth in depths:
        rules, reason = service.rules(depth), service.closed(depth)
        found.append(
            DepthOption(
                depth=depth,
                open=reason is None,
                reason=reason,
                max_cost_usd=rules.limits.max_cost_usd if service.model else 0,
                rounds=rules.rounds,
                runs_per_day=rules.max_per_day,
            )
        )
    model = service.model.name if service.model else None
    return json_response(ResearchOptions(model=model, depths=found))


@api.get(
    "/research/runs/{run_id}/events",
    tags=["research"],
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {"text/event-stream": {}},
            "description": "Server-sent events: `run` (ResearchRunState) and `step` (ResearchStep)",
        }
    },
    dependencies=[VIEWER],
)
async def research_events(
    app: App,
    request: Request,
    who: Who,
    run_id: Id,
    after: Annotated[int, Query(ge=0, description="The id of the last step you have")] = 0,
) -> Response:
    """A run's timeline: every step so far, then each new one until the run ends. Whoever comes
    back after a lost connection sees all of it again."""
    record = await app.research.store.get(run_id, requested_by=who.owner)
    if record is None:
        raise ApiError(404, "not_found", "There is no research run with that id.")
    return event_stream(app, request, Role.VIEWER, _follow(app, record, after))


async def _follow(app: Services, record: RunRecord, after: int) -> AsyncGenerator[bytes]:
    store = app.research.store
    said, quiet = None, 0
    while True:
        # The status first: the steps of a run that is over are then all there.
        steps = await store.steps(record.id, after=after)
        if said != record.status:
            said = record.status
            yield encode("run", _state(record).model_dump(mode="json"))
        for step in steps:
            after = step.id
            yield encode("step", ResearchStep(**step.model_dump()).model_dump(mode="json"))
        if record.status.finished:
            return
        quiet = 0 if steps else quiet + 1
        if quiet % _QUIET_LOOKS == _QUIET_LOOKS - 1:
            yield b": still working\n\n"
        await asyncio.sleep(_LOOK_SECONDS)
        newest = await store.get(record.id)
        if newest is None:
            return
        record = newest


def _state(record: RunRecord) -> ResearchRunState:
    debate = _DEBATE if record.request.depth == "committee" else []
    return ResearchRunState(
        run_id=record.id,
        symbol=record.request.symbol,
        question=record.request.question,
        depth=record.request.depth,
        status=record.status.value,
        error=record.error,
        created_at=record.created_at,
        updated_at=record.updated_at,
        steps=[s for s in [*_STEPS, *debate] if s not in record.state.get("skip", [])],
    )


@api.get("/admin/ai-usage", response_model=AiUsage, tags=["admin"], dependencies=[ADMIN])
async def ai_usage(app: App, days: Annotated[int, Query(ge=1, le=90)] = 30) -> Response:
    """What the AI cost, by day, person and feature, beside its caps."""
    ledger = app.ledger
    lines, month, billing = await asyncio.gather(
        ledger.lines(days), ledger.month(), app.billing.view()
    )
    budget = next(one for one in billing["usage"] if one["meter"] is Meter.AI_COST)
    names = await ledger.names(sorted({line.owner for line in lines}))
    features = []
    for feature, integration in SWITCHES.items():
        caps = ledger.caps(feature)
        features.append(
            FeatureUse(
                feature=feature,
                integration=integration,
                title=catalogue()[integration].title,
                state=app.integrations.state(integration),
                month_usd=month[feature] / MICROS,
                monthly_cap_usd=caps.monthly_usd,
                daily_cap_usd_per_person=caps.daily_usd_per_person,
            )
        )
    return json_response(
        AiUsage(
            model=app.settings.gemini_model if app.model is not None else None,
            input_usd_per_million=float(ledger.prices.input_usd),
            output_usd_per_million=float(ledger.prices.output_usd),
            days=days,
            budget_used_usd=budget["used"] / MICROS,
            budget_usd=None if budget["limit"] is None else budget["limit"] / MICROS,
            features=features,
            rows=[
                UsageRow(
                    day=line.day,
                    owner=line.owner,
                    name=names[line.owner],
                    feature=line.feature,
                    calls=line.calls,
                    failed=line.failed,
                    input_tokens=line.input_tokens,
                    output_tokens=line.output_tokens,
                    cost_usd=line.cost_micros / MICROS,
                )
                for line in lines
            ],
        )
    )
