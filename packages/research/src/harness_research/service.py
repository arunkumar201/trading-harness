"""Queues research, runs it in a worker, and stops it when asked or when time is up."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
import time
import uuid
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager, AbstractContextManager, nullcontext
from types import SimpleNamespace
from typing import Any

from harness.tools import ToolError

from harness_research.agents import SPECIALISTS
from harness_research.agents.base import Specialist
from harness_research.checkpoint import Checkpoint, Journal, LostRun, RunTool
from harness_research.model import Model
from harness_research.news import NewsSource, SampleNews
from harness_research.orchestrator import Orchestrator, build_report
from harness_research.plan import ALWAYS, research_plan
from harness_research.store_interface import Isolation, RunStore
from harness_research.types import Limits, Report, RunRecord, RunRequest, RunStatus

log = logging.getLogger("harness_research")

Traced = Callable[[str], AbstractContextManager[object]]
"""Runs the work inside it under a trace id."""
Counted = Callable[[], AbstractAsyncContextManager[Any]]
"""Around the start of a run: counts it, or refuses it. ``counts = False`` on what it gives says
that nothing new was started."""


def uncounted() -> AbstractAsyncContextManager[Any]:
    return nullcontext(SimpleNamespace())


class _StoreDown(Exception):
    """The database could not be written. The run is still good."""


def _is(error: BaseException, group: BaseExceptionGroup[Any] | None, kind: type) -> bool:
    return isinstance(error, kind) or bool(group and group.subgroup(lambda e: isinstance(e, kind)))


class ResearchService:
    def __init__(
        self,
        store: RunStore,
        run_tool: RunTool,
        news: NewsSource,
        model: Model | None,
        *,
        limits: Limits | None = None,
        specialists: Sequence[Specialist] = SPECIALISTS,
        max_active: int = 3,
        max_per_day: int = 20,
        lease_seconds: float = 30.0,
        heartbeat_seconds: float = 0.5,
        trace_id: Callable[[], str] = str,
        traced: Traced = nullcontext,
        requester: Callable[[], str] = str,
        isolation: Isolation | None = None,
        use: Counted = uncounted,
    ) -> None:
        """``heartbeat_seconds`` is how often a worker looks whether its run was cancelled.

        Calls must stop within 2 seconds of a cancel, so it leaves room for a slow or failed look.
        """
        self.store = store
        self.news = news
        self.model = model
        self.limits = limits or Limits()
        self._run_tool = run_tool
        self._names = tuple(s.name for s in specialists)
        self._orchestrator = Orchestrator(run_tool, news, model, self.limits, specialists)
        self._max_active = max_active
        self._max_per_day = max_per_day
        self._lease = lease_seconds
        self._heartbeat = heartbeat_seconds
        self._trace_id = trace_id
        self._traced = traced
        self.requester = requester
        self._isolation = isolation or Isolation()
        self._use = use

    async def _known(self, symbol: str) -> str:
        symbol = symbol.strip().upper()
        found = await self._run_tool("list_instruments", {"query": symbol, "limit": 5000})
        if not any(row["symbol"] == symbol for row in found.data["instruments"]):
            raise ToolError(f"There is no stock called {symbol} here. list_instruments lists them.")
        return symbol

    async def plan(self, symbol: str, question: str = "") -> dict[str, Any]:
        """What :meth:`start` would do. Nothing is started or counted."""
        return {
            "symbol": await self._known(symbol),
            "question": " ".join(question.split()),
            **research_plan(
                self._names,
                self.limits,
                has_model=self.model is not None,
                sample_news=isinstance(self.news, SampleNews),
            ),
        }

    async def start(
        self, symbol: str, question: str = "", researchers: Sequence[str] | None = None
    ) -> tuple[RunRecord, bool]:
        """Queue research on one stock. ``(run, False)`` if this caller's same request
        is already waiting. ``researchers`` leaves the others out; price and risk always run."""
        symbol = await self._known(symbol)
        skip = [
            name
            for name in self._names
            if researchers is not None and name not in researchers and name not in ALWAYS
        ]
        async with self._use() as use:
            record, created = await self.store.create(
                RunRequest(symbol=symbol, question=" ".join(question.split())),
                max_active=self._max_active,
                max_per_day=self._max_per_day,
                trace_id=self._trace_id(),
                requested_by=self.requester(),
                skip=skip,
            )
            use.counts = created
        return record, created

    def progress(self, record: RunRecord) -> list[dict[str, str]]:
        """How far each researcher and the reviewer are, from what the run has saved."""
        checkpoint = Checkpoint.model_validate(record.state)
        running = record.status is RunStatus.RUNNING
        unfinished = "stopped" if record.status.finished else "working" if running else "waiting"

        def state(name: str) -> str:
            if name in checkpoint.skip:
                return "skipped"
            found = checkpoint.findings.get(name)
            if found is None:
                return unfinished
            return "failed" if found.failed else "done"

        rows = [{"name": name, "state": state(name)} for name in self._names]
        # The reviewer only starts once every researcher is in.
        reviewing = all(n in checkpoint.findings or n in checkpoint.skip for n in self._names)
        if checkpoint.review is not None:
            review = "done"
        else:
            review = unfinished if reviewing or record.status.finished else "waiting"
        return [*rows, {"name": "reviewer", "state": review}]

    async def work(self, stop: asyncio.Event, *, concurrency: int = 2, idle: float = 1.0) -> None:
        """Run queued research until ``stop`` is set. The app's worker process calls this.

        Cancelling it leaves runs in progress to be claimed again when their lease lapses.
        """

        async def loop() -> None:
            owner = f"{socket.gethostname()}-{uuid.uuid4().hex}"
            failing = False
            while not stop.is_set():
                pause = idle
                try:
                    busy = await self.run_one(owner)
                    failing = False
                except Exception:  # the database may be away; try again rather than die
                    if not failing:  # once per outage, not once a second
                        log.exception("research_worker_failed")
                    failing, busy, pause = True, False, max(idle, 5.0)
                if not busy:
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(stop.wait(), pause)

        async with asyncio.TaskGroup() as group:
            for _ in range(concurrency):
                group.create_task(loop())

    async def run_one(self, owner: str) -> bool:
        """Claim and finish one run. False when nothing is waiting."""
        record = await self.store.claim(owner, lease_seconds=self._lease)
        if record is None:
            return False
        checkpoint = Checkpoint.model_validate(record.state)
        within = self._isolation.within(record.organisation_id)
        with within, self._traced(checkpoint.trace_id):
            await self._run(record, owner, checkpoint)
        return True

    async def _run(self, record: RunRecord, owner: str, checkpoint: Checkpoint) -> None:
        async def save(state: dict[str, Any]) -> None:
            try:
                held = await self.store.save_state(record.id, owner, state)
            except Exception as error:
                raise _StoreDown from error
            if not held:
                raise LostRun

        journal = Journal(checkpoint, save)
        task = asyncio.create_task(self._research(record, journal))
        try:
            if await self._watch(record, owner, task):
                await task
                await self._finish(record, owner, journal)
        except BaseException as error:
            if isinstance(error, asyncio.CancelledError):
                raise
            group = error if isinstance(error, BaseExceptionGroup) else None
            if _is(error, group, LostRun):
                pass
            elif _is(error, group, _StoreDown):
                # Leave the run as it is: its lease lapses and it resumes from the checkpoint.
                log.warning("research_store_unavailable", extra={"run": record.id})
            else:
                await self._fail(record, owner, error)
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def _watch(self, record: RunRecord, owner: str, task: asyncio.Task[None]) -> bool:
        """Keep the lease while ``task`` runs. False when the run was cancelled or taken over.

        A heartbeat that can't be written is retried until the lease would have lapsed.
        """
        held_at = time.monotonic()
        while not task.done():
            await asyncio.wait({task}, timeout=self._heartbeat)
            if task.done():
                break
            try:
                beat = await self.store.heartbeat(record.id, owner, lease_seconds=self._lease)
            except Exception:
                log.warning("research_heartbeat_failed", extra={"run": record.id})
                if time.monotonic() - held_at < self._lease:
                    continue
                beat = "lost"
            held_at = time.monotonic()
            if beat != "ok":
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                if beat == "cancel":
                    await self._end(record, owner, RunStatus.CANCELLED)
                return False
        return True

    async def _research(self, record: RunRecord, journal: Journal) -> None:
        """Run the graph in the time the run has left, counting time across restarts."""
        remaining = self.limits.max_seconds - journal.checkpoint.elapsed_seconds
        limit = asyncio.timeout(max(remaining, 0))
        try:
            async with limit:
                await self._orchestrator.run(record.request, journal)
        except TimeoutError:
            if not limit.expired():  # something else timed out; it is not the run's time limit
                raise
            log.warning("research_time_limit", extra={"run": record.id})

    async def _finish(self, record: RunRecord, owner: str, journal: Journal) -> None:
        report = build_report(record.id, record.request, journal, self._names)
        if journal.checkpoint.review is None:
            report.warnings.append(
                f"Stopped at the time limit of {self.limits.max_seconds:g} seconds."
            )
        if report.claims:
            await self._end(record, owner, RunStatus.DONE, report=report)
        else:
            reason = " ".join(report.warnings) or "No claim had a source."
            await self._end(record, owner, RunStatus.FAILED, report=report, error=reason[:1000])

    async def _end(
        self,
        record: RunRecord,
        owner: str,
        status: RunStatus,
        *,
        report: Report | None = None,
        error: str | None = None,
    ) -> None:
        """Finish a run. If that can't be written, the run stays as it is and resumes later."""
        try:
            held = await self.store.finish(record.id, owner, status, report=report, error=error)
        except Exception as failure:
            raise _StoreDown from failure
        if held:
            log.info("research_ended", extra={"run": record.id, "status": status.value})

    async def _fail(self, record: RunRecord, owner: str, error: BaseException) -> None:
        log.error("research_failed", exc_info=error, extra={"run": record.id})
        await self.store.finish(
            record.id,
            owner,
            RunStatus.FAILED,
            error="The research failed because of a problem on our side.",
        )
