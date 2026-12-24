"""After each trading day, compares every organisation's paper account with its trades.

    account_checks:2026-12-21            queues one check for each organisation
    account_check:2026-12-21:<its id>    makes the check and keeps the report as its progress

A difference fails the job, which raises the alert JobsFailing. The check only reads: what it
brings level to compare is rolled back. It looks at the account as it is now, so a day on which no
worker ran has no check, and none is made up for it later.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

import structlog

from harness_api.account_checks import KIND, session_to_check
from harness_api.core.reconcile import Report, examine
from harness_api.db import Sessions
from harness_api.organisations import Organisations
from harness_api.paper import account_id_of
from harness_api.tenancy import current_organisation
from harness_api.worker.queue import JobQueue, NewJob
from harness_api.worker.runner import Failed, JobFunction, Run

log = structlog.get_logger("harness_api.worker.jobs.account_check")

ALL = "account_checks"
_KEEP = 50  # differences in a report; the count has them all


def plan(now: datetime) -> list[NewJob]:
    day, start = session_to_check(now)
    return [NewJob(f"{ALL}:{day}", ALL, {"day": day.isoformat()}, start)]


class AccountChecks:
    def __init__(
        self, queue: JobQueue, sessions: Sessions, organisations: Organisations, prices: str
    ) -> None:
        """``prices`` is the name of the price source, which is part of an account's id."""
        self._queue = queue
        self._sessions = sessions
        self._organisations = organisations
        self._prices = prices

    def functions(self) -> Mapping[str, JobFunction]:
        return {ALL: self._all, KIND: self._one}

    async def _all(self, run: Run) -> None:
        day, active = run.payload["day"], await self._organisations.active()
        for organisation in active:
            key = f"{KIND}:{day}:{organisation}"
            await self._queue.add(NewJob(key, KIND, {"day": day}, organisation_id=organisation))
        await run.save({"accounts": len(active)})

    async def _one(self, run: Run) -> None:
        account_id = account_id_of(current_organisation(), self._prices)
        report = await self._look(account_id)
        if not report.ok:
            # SQLite gives no snapshot, so a trade in between can look like a difference.
            report = await self._look(account_id)
        saved, count = report.to_json(), len(report.differences)
        await run.save(
            saved | {"differences": saved["differences"][:_KEEP], "difference_count": count}
        )
        log.info("account_checked", account=account_id, fills=report.fills, differences=count)
        if count:
            # An operator reads this text, so it holds nothing of what is in the account.
            raise Failed(f"The account doesn't fit its trades. Differences: {count}.")

    async def _look(self, account_id: str) -> Report:
        async with self._sessions() as session:  # never committed
            return await examine(session, account_id)
