"""One ``Core`` for each organisation's paper account, in one process.

Each has its own queue, lease, limits and recovery, so what holds one up doesn't hold up another.
The first organisation's leads: only while this process holds that lease does it open the others. So
one process has all accounts, and ``scripts/halt.sh`` reaches them all.

An installation with one organisation runs that one ``Core``, as it always did.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import structlog
from prometheus_client import Gauge
from sqlalchemy.exc import SQLAlchemyError

from harness_api.core.service import Core

log = structlog.get_logger("harness_api.core")

NOT_READY = Gauge(
    "core_accounts_not_ready", "Accounts of other organisations that take no orders and should"
)
DAILY_LOSS = Gauge(
    "core_daily_loss_used_ratio",
    "Share of the daily loss limit used by the account nearest to it. 1 is the whole limit",
)

_LOOK_SECONDS = 2.0
_TRY_AGAIN_SECONDS = 15.0


@dataclass(slots=True)
class _Running:
    core: Core
    stop: asyncio.Event
    task: asyncio.Task[None]


def daily_loss_used(state: Mapping[str, Any]) -> Decimal:
    """From a saved account. This only reports: ``harness.risk`` stops trading at the limit."""
    held = state["positions"].values()
    equity = Decimal(state["cash"]) + sum(Decimal(p["last_price"]) * p["quantity"] for p in held)
    loss = Decimal(state["day_start_equity"]) - equity
    return max(loss, Decimal(0)) / Decimal(str(state["limits"]["max_daily_loss"]))


class Fleet:
    def __init__(
        self,
        first: Core,
        make: Callable[[str], Core],
        organisations: Callable[[], Awaitable[Iterable[str]]],
        *,
        look_every: float = _LOOK_SECONDS,
    ) -> None:
        """``organisations`` gives the ids of those that may trade, the first one or not."""
        self.first = first
        self._make = make
        self._organisations = organisations
        self._look_every = look_every
        self._others: dict[str, _Running] = {}
        self._not_before: dict[str, float] = {}
        self._wanted: set[str] = set()
        first.stop_others = self._stop_others

    def find(self, organisation: str) -> Core | None:
        """The one that takes this organisation's commands. None while it isn't running."""
        if organisation == self.first.organisation_id:
            return self.first
        running = self._others.get(organisation)
        return None if running is None else running.core

    def not_ready(self) -> int:
        """How many of the other accounts should be trading and can't: not open yet, stopped by an
        error, or with books that don't match."""
        count = 0
        for organisation in self._wanted:
            core = self.find(organisation)
            if core is None or not core.ready() or core.paper.books.status != "ok":
                count += 1
        return count

    def worst_daily_loss(self) -> Decimal:
        """The largest ``daily_loss_used`` of the open accounts. A label can't say whose it is."""
        cores = [self.first, *(running.core for running in self._others.values())]
        worst = Decimal(0)
        for core in cores:
            if not core.ready() or (saved := core.paper.saved) is None:
                continue
            try:
                worst = max(worst, daily_loss_used(saved[1]))
            except Exception as error:  # a damaged account must not end the look at the others
                log.warning(
                    "daily_loss_unreadable",
                    account=core.lease.account_id,
                    error=type(error).__name__,
                )
        return worst

    async def run(self, stop: asyncio.Event) -> None:
        """Until ``stop``. Raises ``LeaseLost`` when the first account's lease is lost."""
        leading = asyncio.create_task(self.first.run(stop))
        looking = asyncio.create_task(self._look())
        try:
            await leading
        finally:
            looking.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await looking
            for running in self._others.values():
                running.stop.set()
            tasks = [running.task for running in self._others.values()]
            await asyncio.gather(*tasks, return_exceptions=True)
            self._others.clear()

    async def _look(self) -> None:
        """Open an account for a new organisation, and close that of a suspended one."""
        while True:
            await asyncio.sleep(self._look_every)
            if self.first.phase != "ready":
                continue
            DAILY_LOSS.set(float(self.worst_daily_loss()))
            try:
                wanted = set(await self._organisations()) - {self.first.organisation_id}
            except (SQLAlchemyError, OSError) as error:
                log.warning("organisations_unreadable", error=type(error).__name__)
                continue
            self._wanted = wanted
            NOT_READY.set(self.not_ready())
            now = asyncio.get_running_loop().time()
            for organisation, running in list(self._others.items()):
                if running.task.done():
                    self._ended(organisation, running, now)
                elif organisation not in wanted:
                    running.stop.set()  # it finishes the command it has, and gives the lease back
            for organisation in wanted - self._others.keys():
                if now >= self._not_before.get(organisation, 0):
                    self._open(organisation)

    def _open(self, organisation: str) -> None:
        core, stop = self._make(organisation), asyncio.Event()
        self._others[organisation] = _Running(core, stop, asyncio.create_task(core.run(stop)))

    def _ended(self, organisation: str, running: _Running, now: float) -> None:
        """One account that can't go on is tried again later, and never ends the others."""
        del self._others[organisation]
        error = None if running.task.cancelled() else running.task.exception()
        if error is not None:
            log.error("account_stopped", account=running.core.lease.account_id, exc_info=error)
            self._not_before[organisation] = now + _TRY_AGAIN_SECONDS

    async def _stop_others(self, by: str, reason: str) -> None:
        """The stop for everybody. An error here reaches the caller, who leaves the halt file."""
        stops = [running.core.stop_trading(by, reason) for running in self._others.values()]
        done = await asyncio.gather(*stops, return_exceptions=True)
        for error in done:
            if isinstance(error, BaseException):
                raise error


__all__ = ["Fleet"]
