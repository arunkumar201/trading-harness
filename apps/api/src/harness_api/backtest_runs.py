"""Backtests that a worker runs in the background: start one, look at it, cancel it.

A run has one id for its whole life. While it waits and runs it is a row of ``jobs``; once done,
its report is a row of ``backtest_runs``. The same person, spec, prices and code give the same id,
so asking twice makes one run. Nobody finds a run of someone else's. The job itself is in
``harness_api.worker.jobs.backtest``.
"""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable, Iterable
from contextlib import AbstractAsyncContextManager, nullcontext
from datetime import UTC, datetime, timedelta
from typing import Any

from harness.market import MarketDataProvider
from harness.research import BacktestSpec
from harness.tools import Tool, ToolError, ToolInput, ToolResult
from pydantic import Field

from harness_api.backtests import BacktestPool
from harness_api.billing import Use
from harness_api.context import FIRST_ORGANISATION, caller
from harness_api.http import ApiError
from harness_api.store import BacktestStore, new_id
from harness_api.worker.queue import Job, JobQueue, JobStatus, NewJob

KIND = "backtest"
_SHOW_ENDED = timedelta(days=1)
_STATES = {JobStatus.CANCELLED: "canceled"}  # the queue's word, and the API's


def job_key(run_id: str) -> str:
    return f"{KIND}:{run_id}"


def run_id_of(key: str) -> str:
    return key.removeprefix(f"{KIND}:")


def _id_for(owner: str, fingerprint: str) -> str:
    """Two people with the same settings get a run each, or one would find the other's.

    A job's key is taken for the whole installation, so another organisation is part of it too.
    """
    where = caller().organisation_id
    if where != FIRST_ORGANISATION:
        owner = f"{where}/{owner}"
    return hashlib.sha256(f"{owner}:{fingerprint}".encode()).hexdigest()[:32]


def _uncounted() -> AbstractAsyncContextManager[Use]:
    return nullcontext(Use())


class BacktestRuns:
    def __init__(
        self,
        queue: JobQueue,
        store: BacktestStore,
        pool: BacktestPool,
        *,
        before_run: Callable[[], Awaitable[None]],
        most_waiting: int,
        use: Callable[[], AbstractAsyncContextManager[Use]] = _uncounted,
    ) -> None:
        """``use`` counts a run against the plan, or refuses it."""
        self._queue = queue
        self._store = store
        self._pool = pool
        self._before_run = before_run
        self._most_waiting = most_waiting
        self._use = use

    async def start(
        self, spec: BacktestSpec, *, version: int | None = None, force: bool = False
    ) -> dict[str, Any]:
        """Queue a run, or return the one that has already been asked for or is done."""
        await self._before_run()
        plan = await self._pool.plan(spec, version)
        run_id = new_id() if force else _id_for(caller().owner, plan.fingerprint)
        known = await self.get(run_id)
        if known is not None and known["state"] not in ("failed", "canceled"):
            return known
        # Everyone's in the organisation. One customer doesn't use up the room of another.
        active = [job for job in await self._recent() if not _ended(job)]
        if len(active) >= self._most_waiting:
            raise ApiError(
                429,
                "too_many_requests",
                f"{len(active)} backtests are waiting or running. Cancel one of yours, or "
                "wait until one is done.",
                headers={"Retry-After": "60"},
            )
        payload = {
            "spec": plan.spec.model_dump(mode="json"),
            "version": plan.version,
            "owner": caller().owner,
            "sessions": plan.sessions,
        }
        async with self._use() as use:
            use.counts = await self._queue.add(NewJob(job_key(run_id), KIND, payload))
            if not use.counts:
                use.counts = await self._queue.restart(job_key(run_id))
        run = await self.get(run_id)
        assert run is not None  # noqa: S101 - it was just added, and jobs are never deleted
        return run

    async def get(self, run_id: str) -> dict[str, Any] | None:
        done = await self._store.get(run_id)
        if done is not None:
            return _finished(done)
        job = await self._queue.get(job_key(run_id))
        if job is None or not _own(job):
            return None
        if job.status is JobStatus.DONE:  # it ended between the two looks
            done = await self._store.get(run_id)
            return None if done is None else _finished(done)
        return {**self._view(job), "report": None}

    async def list_recent(self) -> dict[str, Any]:
        """Finished runs, and the others: those that wait or run, and a day of ended ones."""
        jobs = await self._recent()  # first, so that a run that ends now is in one of the two
        runs = await self._store.list_recent()
        done = {run["id"] for run in runs}
        mine = [job for job in jobs if _own(job) and run_id_of(job.key) not in done]
        return {
            "runs": runs,
            "jobs": [self._view(job) for job in mine],
        }

    async def cancel(self, run_id: str) -> dict[str, Any]:
        """A waiting run ends at once, a running one within about a second."""
        run = await self.get(run_id)
        if run is not None and run["state"] in ("queued", "running"):
            await self._queue.cancel(job_key(run_id))
            run = await self.get(run_id)
        if run is None:
            raise ApiError(404, "not_found", "There is no backtest with that id.")
        if run["state"] in ("done", "failed"):
            raise ApiError(409, "conflict", "This backtest has already ended.")
        return run

    async def _recent(self) -> list[Job]:
        return await self._queue.unfinished(KIND, datetime.now(UTC) - _SHOW_ENDED)

    def _view(self, job: Job) -> dict[str, Any]:
        spec = job.payload["spec"]
        return {
            "id": run_id_of(job.key),
            "created_at": job.created_at,
            "state": _STATES.get(job.status, job.status.value),
            "strategy": spec["strategy"],
            "progress": {
                "done": job.progress.get("done", 0),
                "total": job.progress.get("total", job.payload["sessions"]),
            },
            "cancel_requested": job.cancel_requested,
            "error": self._why(job),
        }

    def _why(self, job: Job) -> str | None:
        if job.status is not JobStatus.FAILED:
            return None
        if job.attempts >= self._queue.max_attempts:  # the text may be a program's, not ours
            return f"The backtest stopped {job.attempts} times before it was done."
        return job.error


def _own(job: Job) -> bool:
    return bool(job.payload["owner"] == caller().owner)


def _ended(job: Job) -> bool:
    return job.status not in (JobStatus.QUEUED, JobStatus.RUNNING)


def _finished(saved: dict[str, Any]) -> dict[str, Any]:
    report = saved["report"]
    sessions = len(report["equity"])
    return {
        **saved,
        "state": "done",
        "strategy": report["spec"]["strategy"],
        "progress": {"done": sessions, "total": sessions},
        "cancel_requested": False,
        "error": None,
    }


# --- chat tools -------------------------------------------------------------------------------


class StartBacktestInput(BacktestSpec):
    """The settings of the run."""


class GetBacktestInput(ToolInput):
    run_id: str = Field(min_length=1, max_length=32, description="Id from start_backtest.")


def backtest_tools(runs: BacktestRuns, provider: MarketDataProvider) -> Iterable[Tool]:
    """Read-only tools: a run changes no money and no account."""

    def result(summary: str, run: dict[str, Any], data: dict[str, Any]) -> ToolResult:
        meta = provider.meta()
        shown = ("state", "strategy", "progress", "error")
        return ToolResult(
            summary=summary,
            data={"run_id": run["id"], **{name: run[name] for name in shown}, **data},
            source=meta.source,
            as_of=meta.as_of.isoformat() if meta.as_of else None,
            synthetic=meta.synthetic,
        )

    async def start(arguments: StartBacktestInput) -> ToolResult:
        run = await runs.start(BacktestSpec.model_validate(arguments.model_dump()))
        if run["state"] == "done":
            return _done(run)
        return result(
            f"The backtest is {run['state']} as {run['id']}. It runs in the background; read it "
            "with get_backtest.",
            run,
            {},
        )

    async def get(arguments: GetBacktestInput) -> ToolResult:
        run = await runs.get(arguments.run_id)
        if run is None:
            raise ToolError("There is no backtest with that id.")
        if run["state"] == "done":
            return _done(run)
        done, total = run["progress"]["done"], run["progress"]["total"]
        summary = {
            "queued": "The backtest is waiting for a worker.",
            "running": f"The backtest is running: {done} of {total} sessions done.",
            "failed": f"The backtest failed. {run['error']}",
            "canceled": "The backtest was cancelled.",
        }[run["state"]]
        return result(summary, run, {})

    return (
        Tool(
            name="start_backtest",
            description="Start a full backtest in the background: whole-share orders through the "
            "paper account, with its risk limits and the charges of each day. Returns a run_id at "
            "once. Say that it is running and stop; read it with get_backtest when asked.",
            input_model=StartBacktestInput,
            handler=start,
        ),
        Tool(
            name="get_backtest",
            description="Read a backtest by its run_id: how far it is, or its result. Pass on the "
            "warnings with the result.",
            input_model=GetBacktestInput,
            handler=get,
        ),
    )


def _done(run: dict[str, Any]) -> ToolResult:
    report, figures = run["report"], run["report"]["figures"] or {}
    metrics, equity, meta = report["metrics"], report["equity"], report["meta"]
    whole = figures.get("whole_period")  # set only if a risk limit stopped the run before its end
    end = equity[-1 if whole is None else figures["sessions"] - 1]
    capital = report["spec"]["initial_capital"]
    name = report["spec"]["strategy"].replace("_", " ").capitalize()
    after = ""
    if whole is not None:
        after = (
            f" A risk limit stopped trading that day. Up to {whole['to']}, with what was still "
            f"held, it returned {_percent(equity[-1]['net'], capital)}."
        )
    return ToolResult(
        summary=f"{name} from {equity[0]['date']} to {end['date']} returned "
        f"{_percent(end['net'], capital)} after costs, against "
        f"{_percent(end['benchmark'], capital)} for holding every stock equally. "
        f"Worst fall: {_percent(metrics['net_max_drawdown'])}.{after}",
        data={
            "run_id": run["id"],
            "state": run["state"],
            # The daily curves are left out: the panel shows them, and a model has no use for them.
            **{k: report[k] for k in ("spec", "warnings", "metrics", "costs", "folds", "meta")},
            "stopped_on": figures.get("stopped_on"),
            "whole_period": whole,
        },
        source=meta["source"],
        as_of=meta["as_of"],
        synthetic=meta["synthetic"],
    )


def _percent(value: float | None, start: float | None = None) -> str:
    if value is None:
        return "unknown"
    return f"{(value if start is None else value / start - 1) * 100:.1f}%"
