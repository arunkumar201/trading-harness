"""Tests of a lead rule on past prices: start one, and read it.

The report is the same for everyone and holds no customer's data, so a test is a job of the
platform and not of an organisation. Its id comes from the rule, the prices and the code, so asking
twice makes one job. The job itself is in ``harness_api.worker.jobs.lead_test``, and its report
stays in the job's row.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Awaitable, Callable
from typing import Literal

from harness.market import MarketDataProvider
from harness_analysis.leads import shares
from harness_analysis.leads.evaluate import (
    CHARGES,
    HorizonResult,
    Report,
    cautions,
    data_version,
)
from harness_market import AnnouncementStore

from harness_api import schemas
from harness_api.http import ApiError
from harness_api.lead_record import NEEDED
from harness_api.worker.queue import Job, JobQueue, JobStatus, NewJob

KIND = "lead_test"
ANNOUNCEMENT = "announcement"
"""The one rule that reads the company announcements."""
_STATES: dict[JobStatus, Literal["queued", "running", "done", "failed"]] = {
    JobStatus.QUEUED: "queued",
    JobStatus.RUNNING: "running",
    JobStatus.DONE: "done",
    JobStatus.FAILED: "failed",
    JobStatus.CANCELLED: "failed",  # nothing in the app cancels one
}


class LeadTests:
    def __init__(
        self,
        queue: JobQueue,
        provider: MarketDataProvider,
        announcements: AnnouncementStore,
        *,
        before_run: Callable[[], Awaitable[None]],
        code_version: str,
    ) -> None:
        self._queue = queue
        self._provider = provider
        self._announcements = announcements
        self._before_run = before_run
        self._code_version = code_version

    async def start(self, rule: schemas.LeadRule) -> schemas.LeadRuleTest:
        """Queue the test of ``rule``, or return the one that these prices already have."""
        await self._before_run()
        version = await asyncio.to_thread(self._version, rule)
        test_id = hashlib.sha256(f"{rule}:{version}:{self._code_version}".encode()).hexdigest()[:32]
        if not await self._queue.add(NewJob(_key(test_id), KIND, {"rule": rule})):
            await self._queue.restart(_key(test_id))  # only if it failed
        test = await self.get(test_id)
        assert test is not None  # noqa: S101 - it was just added, and jobs are never deleted
        return test

    async def get(self, test_id: str) -> schemas.LeadRuleTest | None:
        job = await self._queue.get(_key(test_id))
        if job is None:
            return None
        state = _STATES[job.status]
        return schemas.LeadRuleTest(
            id=test_id,
            rule=job.payload["rule"],
            state=state,
            synthetic=self._provider.synthetic,
            error=self._why(job) if state == "failed" else None,
            report=job.progress["report"] if state == "done" else None,
        )

    def _version(self, rule: str) -> str:
        """Blocks for a moment: it reads every price."""
        if rule != ANNOUNCEMENT:
            return data_version(self._provider.panel(shares(self._provider, gone=True)))
        news = self._announcements.newest(limit=1)
        if not news.items or news.synthetic != self._provider.synthetic:
            raise ApiError(
                400,
                "tool_error",
                "No company announcements are loaded for these stocks, so this rule can't be "
                "tested yet.",
            )
        prices = data_version(self._provider.panel(shares(self._provider, gone=True)))
        return f"{prices}:{news.as_of.isoformat()}"  # when they were last loaded

    def _why(self, job: Job) -> str:
        if job.error is None or job.attempts >= self._queue.max_attempts:
            return "The test stopped before it was done."  # the text may be a program's, not ours
        return job.error


def _key(test_id: str) -> str:
    return f"{KIND}:{test_id}"


def shown(report: Report) -> schemas.LeadRuleReport:
    """The report of the evaluation, with fractions as percent."""
    return schemas.LeadRuleReport(
        source=report.meta.source,
        synthetic=report.meta.synthetic,
        data_version=report.data_version,
        first=report.first,
        last=report.last,
        days=report.days,
        quiet_days=report.quiet_days,
        stocks=report.stocks,
        charges=CHARGES,
        needed=NEEDED,
        results=[_result(result) for result in report.results],
        cautions=cautions(report),
    )


def _result(result: HorizonResult) -> schemas.LeadRuleResult:
    run = result.worst_run
    return schemas.LeadRuleResult(
        horizon=result.horizon,
        leads=result.leads,
        lead_days=result.lead_days,
        open=result.open,
        without_result=result.not_bought,
        stopped=result.stopped,
        gained_pct=_percent(result.gained),
        beat_average_pct=_percent(result.beat_average),
        before_charges_pct=_percent(result.before_charges),
        mean_return_pct=_percent(result.after_charges),
        mean_average_pct=_percent(result.average),
        difference_pct=_percent(result.difference),
        error_pct=_percent(result.error),
        worst_run=None
        if run is None
        else schemas.LeadWorstRun(
            first=run.first, last=run.last, days=run.days, difference_pct=100 * run.difference
        ),
    )


def _percent(fraction: float | None) -> float | None:
    return None if fraction is None else 100 * fraction
