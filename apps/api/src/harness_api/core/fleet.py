"""One ``Core`` for each paper account, in one process.

Each has its own queue, lease and recovery, so what holds one up doesn't hold up another. A stop by
a person, and a change of the limits, is for all accounts of the company: ``core.company``.

The first organisation's leads: only while this process holds that lease does it open the others. So
one process has all accounts, and ``scripts/halt.sh`` reaches them all.

An installation with one shared account runs that one ``Core``, as it always did.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import structlog
from prometheus_client import Gauge
from sqlalchemy.exc import SQLAlchemyError

from harness_api.context import acting_as
from harness_api.core.commands import Request, SetLimits, SetTradingState, not_writer
from harness_api.core.company import Company, everywhere
from harness_api.core.service import Core, halt_file_there
from harness_api.http import ApiError
from harness_api.trader_accounts import AccountKey, TraderAccounts

log = structlog.get_logger("harness_api.core")

NOT_READY = Gauge(
    "core_accounts_not_ready", "Accounts other than the first that take no orders and should"
)

_LOOK_SECONDS = 2.0
_TRY_AGAIN_SECONDS = 15.0
# Each start works out the books again. All at once they would hold up the renewal of the leases, so
# a few go first. One that takes long, such as for a price, gives its place to the next.
_AT_ONCE = 10
_PLACE_SECONDS = 5.0
_NEXT_SECONDS = 0.1
_ONLY_MINE_AWAY = (
    "This was done for your company, but your own account isn't open now. Look at it in a minute."
)


@dataclass(slots=True)
class _Running:
    core: Core
    stop: asyncio.Event
    task: asyncio.Task[None]
    since: float


class Fleet:
    def __init__(
        self,
        first: Core,
        make: Callable[[AccountKey], Core],
        known: TraderAccounts,
        company: Company,
        *,
        look_every: float = _LOOK_SECONDS,
    ) -> None:
        self.first = first
        self._first_key = AccountKey(first.organisation_id)
        self._make = make
        self._known = known
        self._company = company
        self._look_every = look_every
        self._others: dict[AccountKey, _Running] = {}
        self._not_before: dict[AccountKey, float] = {}
        self._wanted: set[AccountKey] = set()
        first.stop_others = self._stop_others

    def find(self, key: AccountKey) -> Core | None:
        """The one that takes the commands for this account. None while it isn't running."""
        if key == self._first_key:
            return self.first
        running = self._others.get(key)
        return None if running is None else running.core

    async def submit(self, request: Request) -> Any:
        """Run a command on the account of whoever sent it. The rows say which that is."""
        command = request.command
        starts = isinstance(command, SetTradingState) and command.state != "HALTED"
        if starts and self.first.halt.file_exists():  # before the company changes
            raise halt_file_there()
        with acting_as(request.sender.caller()):
            told = (
                await self._company.set_state(command.state, command.reason)
                if isinstance(command, SetTradingState)
                else isinstance(command, SetLimits)
                and await self._company.set_limits(command.limits, command.reason)
            )
            mine = await self._known.mine()
            others = [key for key in await self._known.ours() if key != mine] if told else []
        try:
            return await everywhere(
                self._on(mine, request), [self._on(key, request) for key in others]
            )
        except ApiError as error:
            if told and error.code == "not_writer":
                raise ApiError(503, error.code, _ONLY_MINE_AWAY) from None
            raise

    async def _on(self, key: AccountKey, request: Request) -> Any:
        core = self.find(key)
        if core is None:  # new, suspended, or not checked yet
            raise not_writer()
        return await core.commands.submit(request)

    def not_ready(self) -> int:
        """How many of the other accounts should be trading and can't: not open yet, stopped by an
        error, or with books that don't match."""
        count = 0
        for key in self._wanted:
            core = self.find(key)
            if core is None or not core.ready() or core.paper.books.status != "ok":
                count += 1
        return count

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
        """Open an account that is new, and close one that may not trade any more."""
        more = False
        while True:
            await asyncio.sleep(min(_NEXT_SECONDS, self._look_every) if more else self._look_every)
            more = False
            if self.first.phase != "ready":
                continue
            try:
                wanted = [key for key in await self._known.running() if key != self._first_key]
            except (SQLAlchemyError, OSError) as error:
                log.warning("accounts_unreadable", error=type(error).__name__)
                continue
            self._wanted = set(wanted)
            NOT_READY.set(self.not_ready())
            now = asyncio.get_running_loop().time()
            for key, running in list(self._others.items()):
                if running.task.done():
                    self._ended(key, running, now)
                elif key not in self._wanted:
                    running.stop.set()  # it finishes the command it has, and gives the lease back
            starting = sum(
                one.core.phase != "ready" and now - one.since < _PLACE_SECONDS
                for one in self._others.values()
            )
            new = [
                key
                for key in wanted
                if key not in self._others and now >= self._not_before.get(key, 0)
            ]
            places = max(_AT_ONCE - starting, 0)
            for key in new[:places]:
                self._open(key, now)
            more = len(new) > places

    def _open(self, key: AccountKey, now: float) -> None:
        core, stop = self._make(key), asyncio.Event()
        self._others[key] = _Running(core, stop, asyncio.create_task(core.run(stop)), now)

    def _ended(self, key: AccountKey, running: _Running, now: float) -> None:
        """One account that can't go on is tried again later, and never ends the others."""
        del self._others[key]
        error = None if running.task.cancelled() else running.task.exception()
        if error is not None:
            log.error("account_stopped", account=running.core.lease.account_id, exc_info=error)
            self._not_before[key] = now + _TRY_AGAIN_SECONDS

    async def _stop_others(self, by: str, reason: str) -> None:
        """The stop for everybody. An error here reaches the caller, who leaves the halt file. That
        stops the accounts that aren't open now, or can't save it, before they can trade."""
        reached = list(self._others)
        stops = [running.core.stop_trading(by, reason) for running in self._others.values()]
        done = await asyncio.gather(*stops, return_exceptions=True)
        wanted = set(await self._known.running())
        for key, error in zip(reached, done, strict=True):
            # One that was closed just now refuses this too, and trades no more.
            if key in wanted and isinstance(error, BaseException):
                raise error
        if missed := wanted - {self._first_key, *reached}:
            raise RuntimeError(f"{len(missed)} accounts aren't open, so they weren't stopped.")


__all__ = ["Fleet"]
