"""Factor tests as background jobs: start one, look at it, cancel it. The job row holds the result.

A test belongs to whoever started it, and nobody else finds it.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from functools import cache
from typing import Any, Literal

from harness.research import FactorTest, factor_ids, load_factor
from harness.tools import ToolError
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from harness_api.backtests import BacktestPool
from harness_api.context import caller
from harness_api.db import JobRow, Sessions
from harness_api.http import ApiError
from harness_api.services import Services
from harness_api.vibe_factors.settings import ID, FactorSettings
from harness_api.vibe_factors.settings import KIND as KIND
from harness_api.worker.queue import JobQueue, JobStatus, NewJob
from harness_api.worker.runner import Failed, JobFunction, Run

HORIZONS = (1, 5, 10, 20, 60)
_LISTED = 50
_LEAST_STOCKS = 5


State = Literal["queued", "running", "done", "failed", "canceled"]
_STATES: dict[JobStatus, State] = {
    JobStatus.QUEUED: "queued",
    JobStatus.RUNNING: "running",
    JobStatus.DONE: "done",
    JobStatus.FAILED: "failed",
    JobStatus.CANCELLED: "canceled",
}


class FactorSpec(BaseModel):
    factor: str = Field(min_length=2, max_length=40)
    horizon: int = Field(default=5, ge=1, le=60)
    sector: str | None = Field(default=None, max_length=80)
    """None is every stock."""
    years: int = Field(default=3, ge=1, le=20)


class Factor(BaseModel):
    id: str
    name: str
    themes: list[str]
    formula: str


class FactorList(BaseModel):
    factors: list[Factor]
    sectors: list[str]
    horizons: list[int]
    max_stocks: int


class FactorRun(BaseModel):
    id: str
    factor: str
    horizon: int
    sector: str | None
    years: int
    stocks: int
    state: State
    error: str | None
    created_at: datetime
    updated_at: datetime
    result: FactorTest | None = None


class FactorRuns(BaseModel):
    runs: list[FactorRun]
    tried: int
    """How many different factors this person has tested: the more, the likelier a lucky one."""


@cache
def all_factors() -> tuple[Factor, ...]:
    """Loads each factor's own file, so ask for it in a thread the first time."""
    found = []
    for name in factor_ids():
        about: dict[str, Any] = load_factor(name).__alpha_meta__
        found.append(
            Factor(
                id=name,
                name=str(about.get("nickname") or about["id"]),
                themes=list(about.get("theme", [])),
                formula=str(about.get("formula_latex", "")).replace("\\\\", "\\"),
            )
        )
    return tuple(found)


def factor_job(pool: BacktestPool) -> JobFunction:
    async def job(run: Run) -> None:
        asked = run.payload
        start = date.fromisoformat(asked["start"])
        try:
            found = await pool.factor_test(
                asked["factor"], asked["horizon"], asked["symbols"], start
            )
        except ToolError as error:  # another try would end the same way
            raise Failed(str(error)) from error
        await run.save({"result": found.model_dump(mode="json")})

    return job


class FactorLab:
    def __init__(self, app: Services) -> None:
        self._app = app
        self._sessions: Sessions = app.sessions
        self._queue = JobQueue.ours(app.sessions)

    @property
    def _settings(self) -> FactorSettings:
        return self._app.integrations.settings(ID, FactorSettings)

    async def choices(self) -> FactorList:
        instruments = await asyncio.to_thread(self._app.provider.instruments)
        return FactorList(
            factors=list(await asyncio.to_thread(all_factors)),
            sectors=sorted({one.sector for one in instruments if one.sector}),
            horizons=list(HORIZONS),
            max_stocks=self._settings.max_stocks,
        )

    async def start(self, spec: FactorSpec) -> FactorRun:
        limits = self._settings
        if spec.factor not in factor_ids():
            raise ApiError(400, "invalid_request", "There is no factor with that name.")
        if spec.years > limits.max_years:
            raise ApiError(
                400, "invalid_request", f"A test may take {limits.max_years} years at most."
            )
        symbols = await self._universe(spec.sector, limits.max_stocks)
        await self._refuse_over(limits)
        last = await asyncio.to_thread(self._app.provider.last_session)
        run_id = uuid.uuid4().hex
        payload = {
            **spec.model_dump(mode="json"),
            "owner": caller().owner,
            "symbols": symbols,
            "start": (last - timedelta(days=round(365.25 * spec.years))).isoformat(),
        }
        await self._queue.add(NewJob(_key(run_id), KIND, payload))
        return await self.get(run_id)

    async def _universe(self, sector: str | None, most: int) -> list[str]:
        instruments = await asyncio.to_thread(self._app.provider.instruments)
        symbols = [one.symbol for one in instruments if sector in (None, one.sector)]
        if len(symbols) < _LEAST_STOCKS:
            words = f"A factor test needs at least {_LEAST_STOCKS} stocks, and this has fewer."
            raise ApiError(400, "invalid_request", words)
        if len(symbols) > most:
            words = f"That is {len(symbols)} stocks, and {most} are allowed. Choose a sector."
            raise ApiError(400, "invalid_request", words)
        return symbols

    async def _refuse_over(self, limits: FactorSettings) -> None:
        today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        count = select(func.count()).select_from(JobRow).where(*_mine())
        active = JobRow.status.in_([JobStatus.QUEUED, JobStatus.RUNNING])
        async with self._sessions() as session:
            running = await session.scalar(count.where(active)) or 0
            started = await session.scalar(count.where(JobRow.created_at >= today)) or 0
        if running >= limits.runs_at_once:
            words = f"{running} of your tests are waiting or running. Wait until one is done."
        elif started >= limits.runs_per_day:
            words = f"Today's limit of {limits.runs_per_day} tests is used up."
        else:
            return
        raise ApiError(429, "too_many_requests", words, headers={"Retry-After": "60"})

    async def get(self, run_id: str) -> FactorRun:
        async with self._sessions() as session:
            row = await session.scalar(select(JobRow).where(JobRow.id == _key(run_id), *_mine()))
        if row is None:
            raise ApiError(404, "not_found", "There is no factor test with that id.")
        return _view(row, whole=True)

    async def recent(self) -> FactorRuns:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(JobRow).where(*_mine()).order_by(JobRow.created_at.desc()).limit(_LISTED)
            )
            factor = JobRow.payload["factor"].as_string()
            tried = await session.scalar(
                select(func.count(func.distinct(factor))).where(
                    *_mine(), JobRow.status == JobStatus.DONE
                )
            )
            return FactorRuns(runs=[_view(row) for row in rows], tried=tried or 0)

    async def cancel(self, run_id: str) -> FactorRun:
        run = await self.get(run_id)
        if run.state not in ("queued", "running"):
            raise ApiError(409, "conflict", "This test has already ended.")
        await self._queue.cancel(_key(run_id))
        return await self.get(run_id)


def _key(run_id: str) -> str:
    return f"{KIND}:{run_id}"


def _mine() -> Sequence[Any]:
    owner = JobRow.payload["owner"].as_string()
    return (JobRow.kind == KIND, owner == caller().owner)


def _view(row: JobRow, *, whole: bool = False) -> FactorRun:
    asked = row.payload
    result = row.progress.get("result") if whole and row.status == JobStatus.DONE else None
    return FactorRun(
        id=row.id.removeprefix(f"{KIND}:"),
        factor=asked["factor"],
        horizon=asked["horizon"],
        sector=asked["sector"],
        years=asked["years"],
        stocks=len(asked["symbols"]),
        state=_STATES[JobStatus(row.status)],
        error=row.error,
        created_at=row.created_at,
        updated_at=row.updated_at,
        result=result,
    )
