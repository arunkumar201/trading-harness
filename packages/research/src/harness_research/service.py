"""Queues research, runs it in a worker, and stops it when asked or when time is up."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
import uuid
from collections.abc import Sequence
from typing import Any

from harness.tools import ToolError

from harness_research.checkpoint import Checkpoint, Journal, LostRun, RunTool
from harness_research.model import Model
from harness_research.news import NewsSource
from harness_research.orchestrator import Orchestrator, build_report
from harness_research.specialists import SPECIALISTS, Specialist
from harness_research.store_interface import RunStore
from harness_research.types import Limits, RunRecord, RunRequest, RunStatus

log = logging.getLogger("harness_research")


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
        max_active: int = 5,
        max_per_day: int = 50,
        lease_seconds: float = 30.0,
        heartbeat_seconds: float = 2.0,
    ) -> None:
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

    async def start(self, symbol: str, question: str = "") -> tuple[RunRecord, bool]:
        """Queue research on one stock. ``(run, False)`` if the same request is already waiting."""
        symbol = symbol.strip().upper()
        found = await self._run_tool("list_instruments", {"query": symbol, "limit": 5000})
        if not any(row["symbol"] == symbol for row in found.data["instruments"]):
            raise ToolError(f"There is no stock called {symbol} here. list_instruments lists them.")
        return await self.store.create(
            RunRequest(symbol=symbol, question=" ".join(question.split())),
            max_active=self._max_active,
            max_per_day=self._max_per_day,
        )

    async def work(self, stop: asyncio.Event, *, concurrency: int = 2, idle: float = 1.0) -> None:
        """Run queued research until ``stop`` is set. The app's worker process calls this.

        Cancelling it leaves runs in progress to be claimed again when their lease lapses.
        """

        async def loop() -> None:
            owner = f"{socket.gethostname()}-{uuid.uuid4().hex}"
            while not stop.is_set():
                try:
                    busy = await self.run_one(owner)
                except Exception:  # the database may be away; try again rather than die
                    log.exception("research_worker_failed")
                    busy = False
                if not busy:
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(stop.wait(), idle)

        async with asyncio.TaskGroup() as group:
            for _ in range(concurrency):
                group.create_task(loop())

    async def run_one(self, owner: str) -> bool:
        """Claim and finish one run. False when nothing is waiting."""
        record = await self.store.claim(owner, lease_seconds=self._lease)
        if record is None:
            return False

        async def save(state: dict[str, Any]) -> None:
            if not await self.store.save_state(record.id, owner, state):
                raise LostRun

        journal = Journal(Checkpoint.model_validate(record.state), save)
        task = asyncio.create_task(self._research(record, journal))
        try:
            while not task.done():
                await asyncio.wait({task}, timeout=self._heartbeat)
                if task.done():
                    break
                beat = await self.store.heartbeat(record.id, owner, lease_seconds=self._lease)
                if beat != "ok":
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    if beat == "cancel":
                        await self.store.finish(record.id, owner, RunStatus.CANCELLED)
                    return True
            await task
        except LostRun:
            return True
        except BaseExceptionGroup as group:
            if group.subgroup(LostRun) is None:
                await self._fail(record, owner, group)
            return True
        except Exception as error:
            await self._fail(record, owner, error)
            return True
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        await self._finish(record, owner, journal)
        return True

    async def _research(self, record: RunRecord, journal: Journal) -> None:
        """Run the graph in the time the run has left, counting time across restarts."""
        remaining = self.limits.max_seconds - journal.checkpoint.elapsed_seconds
        try:
            async with asyncio.timeout(max(remaining, 0)):
                await self._orchestrator.run(record.request, journal)
        except TimeoutError:
            log.warning("research_time_limit", extra={"run": record.id})

    async def _finish(self, record: RunRecord, owner: str, journal: Journal) -> None:
        report = build_report(record.id, record.request, journal, self._names)
        if journal.checkpoint.review is None:
            report.warnings.append(
                f"Stopped at the time limit of {self.limits.max_seconds:g} seconds."
            )
        if report.claims:
            await self.store.finish(record.id, owner, RunStatus.DONE, report=report)
        else:
            reason = " ".join(report.warnings) or "No claim had a source."
            await self.store.finish(
                record.id, owner, RunStatus.FAILED, report=report, error=reason[:1000]
            )

    async def _fail(self, record: RunRecord, owner: str, error: BaseException) -> None:
        log.error("research_failed", exc_info=error, extra={"run": record.id})
        await self.store.finish(
            record.id,
            owner,
            RunStatus.FAILED,
            error="The research failed because of a problem on our side.",
        )
