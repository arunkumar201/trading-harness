"""What ``core`` does on every start, between taking the lease and taking orders.

1. Load the account. Until the last step nothing can trade, whatever state was saved.
2. Work cash and holdings out again from the fills, and compare them with what is stored.
3. Settle each order whose answer was lost, by asking the execution adapter.
4. Wait for a price for every stock that is held.

If all of that passes, trading goes on in the state it was saved in, with nobody involved. If not,
the account is saved as HALTED with the reason, and only a person can start it again.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import datetime, timedelta

import structlog
from harness.calendar import IST, SessionCalendar
from harness.paper import SYSTEM, PaperAccount
from harness.tools import ToolError
from oq_core.calendar import NSE_CLOSE, NSE_OPEN
from prometheus_client import Counter

from harness_api.core.execution import Execution
from harness_api.core.reconcile import Report, examine
from harness_api.core.repository import Repository
from harness_api.db import Sessions
from harness_api.http import ApiError
from harness_api.paper import Books, PaperService

log = structlog.get_logger("harness_api.core")

DIFFERENCES = Counter(
    "reconciliation_differences_total", "Stored values that did not match the fills at a start"
)


class Recovery:
    def __init__(
        self,
        paper: PaperService,
        sessions: Sessions,
        execution: Execution | None = None,
        *,
        price_wait: timedelta = timedelta(seconds=30),
    ) -> None:
        self._paper = paper
        self._sessions = sessions
        self._execution = execution
        self._price_wait = price_wait
        self._calendar = SessionCalendar(assume_weekdays=True)

    async def run(self) -> None:
        """Raises ``RuntimeError`` when the saved account can't be read at all."""
        books = await self._paper.recover()
        if books.status == "unreadable":
            raise RuntimeError(books.detail)
        await self._level()
        report = await self.check()
        if self._execution is not None:
            await self._execution.recover()
        if not report.ok:
            DIFFERENCES.inc(len(report.differences))
            for found in report.differences:
                log.error(
                    "reconciliation_difference",
                    store=found.store,
                    field=found.field,
                    expected=found.expected,
                    stored=found.stored,
                    events=found.events,
                )
            await self._stop(explain(report))
        elif missing := await self._unpriced():
            log.error("prices_missing", symbols=missing)
            await self._stop(f"No fresh price came for {', '.join(missing)} after a start.")

    async def check(self) -> Report:
        """Compare the books now. Also asked before a person starts trading again."""
        async with self._sessions() as session:
            report = await examine(session, self._paper.account_id)
        self._paper.books = (
            Books("ok", "The books agree.")
            if report.ok
            else Books("differences", explain(report), tuple(map(str, report.differences)))
        )
        return report

    async def _level(self) -> None:
        async with self._sessions() as session:
            await Repository(self._paper.account_id).level(session)
            if self._paper.fence is not None:
                await self._paper.fence(session)
            await session.commit()

    async def _stop(self, reason: str) -> None:
        def halt(account: PaperAccount) -> None:
            # An account that was already stopped keeps its first reason.
            if account.trading_state != "HALTED":
                account.set_trading_state("HALTED", actor=SYSTEM, reason=reason)

        await self._paper.apply(halt, "account.recover", reason)

    async def _unpriced(self) -> Sequence[str]:
        """Held stocks that still have no price when the time is up."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._price_wait.total_seconds()
        while True:
            if self._execution is not None and not self._open(self._execution.now()):
                return ()  # no trade can come, and none can fill an order
            missing = await self._missing()
            if not missing or loop.time() >= deadline:
                return missing
            await asyncio.sleep(0.25)

    async def _missing(self) -> Sequence[str]:
        try:
            return await self._paper.apply(lambda account: account.unpriced(), "account.refresh")
        except (ToolError, OSError):  # the price source is away
            _, state = self._paper.saved or (0, {"positions": {}})
            return sorted(state["positions"])

    def _open(self, now: datetime) -> bool:
        local = now.astimezone(IST)
        return self._calendar.is_session(local.date()) and NSE_OPEN <= local.time() < NSE_CLOSE


def explain(report: Report) -> str:
    more = len(report.differences) - 1
    rest = f" (and {more} more)" if more else ""
    return f"The books don't match: {report.differences[0]}{rest}."


def refuse(report: Report) -> ApiError:
    return ApiError(409, "conflict", f"{explain(report)} Trading stays stopped.")


__all__ = ["DIFFERENCES", "Recovery", "explain", "refuse"]
