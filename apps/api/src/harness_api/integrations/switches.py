"""Which integrations are on, in this process. Every process has one ``Switches``.

It reads the database when PostgreSQL says that something changed, and every 15 seconds in case it
didn't. Whoever asks ``is_on`` gets the answer from memory. While the database is away everything
stays as it was, and what was never read is off.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import socket
from collections.abc import Awaitable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

import structlog
from harness.tools import Health, ToolError
from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from harness_api.db import (
    SWITCHED,
    IntegrationRow,
    IntegrationStatusRow,
    Sessions,
    listening,
)
from harness_api.integrations.catalogue import catalogue
from harness_api.integrations.spec import AnySpec, IntegrationSettings, ProcessName, State
from harness_api.settings import Settings

log = structlog.get_logger("harness_api.integrations")

POLL_SECONDS = 15.0
_CHECK_SECONDS = 10.0
_FORGET = timedelta(minutes=10)
_STATES: dict[Health, State] = {
    Health.OK: "live",
    Health.DEGRADED: "degraded",
    Health.DOWN: "error",
    Health.NOT_CONFIGURED: "needs_setup",
}


@dataclass(frozen=True, slots=True)
class Switch:
    """What was chosen for one integration: by an admin, or by ``.env`` while nobody has."""

    on: bool
    settings: IntegrationSettings
    revision: int = 0
    updated_by: str | None = None
    updated_at: datetime | None = None
    problem: str | None = None


@dataclass(frozen=True, slots=True)
class Now:
    """How one integration is in this process."""

    switch: Switch
    running: bool
    state: State
    detail: str


class Parts:
    """What a process starts for an integration. This one starts nothing."""

    async def start(self, spec: AnySpec, settings: IntegrationSettings) -> None:
        """May raise. A ``ToolError`` has a sentence for the admin."""

    async def stop(self, spec: AnySpec) -> None: ...

    async def health(self, spec: AnySpec) -> tuple[Health, str]:
        return Health.OK, "Running."


def switch_of(spec: AnySpec, row: IntegrationRow | None, env: Settings) -> Switch:
    usual = spec.defaults(env) if spec.defaults else spec.settings()
    if row is None:
        return Switch(spec.on_by_default(env), usual)
    # Another version of the app may have saved fields that this one doesn't have.
    kept = {name: row.settings[name] for name in spec.settings.model_fields if name in row.settings}
    problem = None
    try:
        settings = spec.settings.model_validate(usual.model_dump() | kept)
    except ValidationError:
        settings, problem = usual, "Its saved settings no longer fit. Check them and save again."
    return Switch(row.enabled, settings, row.revision, row.updated_by, row.updated_at, problem)


def missing_env(spec: AnySpec, env: Settings) -> str | None:
    """What `.env` lacks, in a sentence for whoever runs this server."""
    names = [value.name for value in spec.env if value.required and not env.env_value(value.name)]
    return f"Missing in .env: {', '.join(names)}. {spec.setup}".strip() if names else None


def on_sample(spec: AnySpec, env: Settings) -> bool:
    """Whether it shows made-up figures, because nobody set it up and nothing here is real yet."""
    return spec.has_sample and env.market_provider == "synthetic" and bool(missing_env(spec, env))


@dataclass(slots=True)
class Switches:
    process: ProcessName
    sessions: Sessions
    env: Settings
    parts: Parts = field(default_factory=Parts)
    poll_seconds: float = POLL_SECONDS
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    """Set once something of this process is turned on or off or has new settings. Then there is a
    new one."""
    instance: str = field(default_factory=lambda: f"{socket.gethostname()}:{os.getpid()}"[-128:])
    _now: dict[str, Now] = field(default_factory=dict)
    _jobs: dict[str, str] = field(default_factory=dict)
    _news: asyncio.Event = field(default_factory=asyncio.Event)
    _turn: asyncio.Lock = field(default_factory=asyncio.Lock)
    _pruned_at: datetime | None = None

    # --- "is it on?" ---------------------------------------------------------------------------

    def is_on(self, integration: str) -> bool:
        """Turned on, set up and started here. The service behind it may still be down."""
        now = self._now.get(integration)
        return now is not None and now.running

    def settings[S: IntegrationSettings](self, integration: str, kind: type[S]) -> S:
        """As the admin has them now. Ask each time, since they can change."""
        now = self._now.get(integration)
        found = (
            now.switch if now else switch_of(catalogue()[integration], None, self.env)
        ).settings
        if not isinstance(found, kind):
            raise TypeError(f"The settings of {integration} are not {kind.__name__}")
        return found

    def state(self, integration: str) -> State:
        now = self._now.get(integration)
        return now.state if now else "off"

    def add_job(self, kind: str, integration: str) -> None:
        self._jobs[kind] = integration

    def job_is_on(self, kind: str) -> bool:
        """True for a job that belongs to no integration."""
        owner = self._jobs.get(kind)
        return owner is None or self.is_on(owner)

    # --- keeping up ----------------------------------------------------------------------------

    async def run(self, engine: AsyncEngine | None = None) -> None:
        """Follow the switches until cancelled. ``engine`` lets PostgreSQL tell of a change."""
        failing = False
        while True:
            try:
                async with listening(engine, SWITCHED, self._news.set):
                    while True:
                        self._news.clear()
                        await self.apply()
                        await self.check()
                        failing = False
                        await self._wait()
            except (SQLAlchemyError, OSError) as error:
                if not failing:  # once per outage
                    log.warning("integrations_unread", error=type(error).__name__)
                failing = True
                await self._wait()
            except Exception:  # a fault of ours must not leave the switches stuck
                log.exception("integrations_failed")
                await self._wait()

    async def _wait(self) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._news.wait(), self.poll_seconds)

    async def apply(self) -> None:
        """Read the switches and start or stop what changed."""
        async with self._turn:
            async with self.sessions() as session:
                rows = {row.id: row for row in await session.scalars(select(IntegrationRow))}
            for spec in catalogue().values():
                await self._apply(spec, rows.get(spec.id))

    async def _apply(self, spec: AnySpec, row: IntegrationRow | None) -> None:
        switch = switch_of(spec, row, self.env)
        old = self._now.get(spec.id)
        same = old is not None and (old.switch.on, old.switch.settings, old.switch.problem) == (
            switch.on,
            switch.settings,
            switch.problem,
        )
        failed = old is not None and old.state == "error" and not old.running
        if old and same and not failed:  # what could not start is tried again
            self._now[spec.id] = replace(old, switch=switch)
            return
        if old and old.running:
            # From here on nobody may use it, also while it is still closing.
            self._now[spec.id] = replace(old, running=False, state="starting")
            await self._stop(spec)
        self._now[spec.id] = now = await self._start(spec, switch, again=failed)
        if old is None or old.running != now.running or old.switch.settings != switch.settings:
            log.info("integration_switched", integration=spec.id, on=now.running, state=now.state)
            if self.process in spec.processes:
                self.changed.set()
                self.changed = asyncio.Event()

    async def _start(self, spec: AnySpec, switch: Switch, *, again: bool) -> Now:
        if not switch.on:
            return Now(switch, False, "off", "Turned off.")
        if (missing := missing_env(spec, self.env)) and not on_sample(spec, self.env):
            return Now(switch, False, "needs_setup", missing)
        if switch.problem:
            return Now(switch, False, "error", switch.problem)
        if self.process not in spec.processes:
            return Now(switch, True, "live", "Runs in another process.")
        try:
            await self.parts.start(spec, switch.settings)
        except Exception as error:
            known = isinstance(error, ToolError)
            if not known and not again:  # it is tried at every look
                log.exception("integration_not_started", integration=spec.id)
            await self._stop(spec)  # whatever part of it did start
            detail = str(error) if known else "It could not start. The log says why."
            return Now(switch, False, "error", detail)
        return Now(switch, True, "starting", "Waiting for its first answer.")

    async def _stop(self, spec: AnySpec) -> None:
        try:
            await self.parts.stop(spec)
        except Exception:
            log.exception("integration_not_stopped", integration=spec.id)

    async def check(self) -> None:
        """Ask each one that runs here how it is, and tell the other processes."""
        mine = [spec for spec in catalogue().values() if self.process in spec.processes]
        # When this is cancelled, a group waits until each has let go of the database. ``gather``
        # leaves them behind, and SQLite then never ends the ones that are cancelled again.
        async with asyncio.TaskGroup() as group:
            for spec in mine:
                group.create_task(self._check(spec))
        await self._report(mine)

    async def _check(self, spec: AnySpec) -> None:
        asked = self._now.get(spec.id)
        if asked is None or not asked.running:
            return
        health, detail = await health_within(self.parts.health(spec))
        now = self._now[spec.id]
        if now.running and now.switch == asked.switch:  # it may have been turned off meanwhile
            self._now[spec.id] = replace(now, state=_STATES[health], detail=detail)

    async def _report(self, specs: Sequence[AnySpec]) -> None:
        at = datetime.now(UTC)
        rows = [
            {
                "id": spec.id,
                "process": self.process,
                "instance": self.instance,
                "revision": now.switch.revision,
                "state": now.state,
                "detail": now.detail,
                "checked_at": at,
            }
            for spec in specs
            if (now := self._now.get(spec.id))
        ]
        if not rows:
            return
        table = IntegrationStatusRow
        async with self.sessions.begin() as session:
            on_postgres = session.get_bind().dialect.name == "postgresql"
            insert = (postgresql.insert if on_postgres else sqlite.insert)(table).values(rows)
            await session.execute(
                insert.on_conflict_do_update(
                    index_elements=["id", "process", "instance"],
                    set_={
                        name: insert.excluded[name]
                        for name in ("revision", "state", "detail", "checked_at")
                    },
                )
            )
            if self._pruned_at is None or at - self._pruned_at > _FORGET:
                await session.execute(delete(table).where(table.checked_at < at - _FORGET))
                self._pruned_at = at

    async def close(self) -> None:
        """Stop everything that runs here, when the process ends."""
        async with self._turn:
            for spec in catalogue().values():
                if self.is_on(spec.id):
                    self._now[spec.id] = replace(self._now[spec.id], running=False)
                    await self._stop(spec)


async def health_within(asking: Awaitable[tuple[Health, str]]) -> tuple[Health, str]:
    """An answer in any case: a sentence for the admin in place of an error or a long wait."""
    try:
        async with asyncio.timeout(_CHECK_SECONDS):
            return await asking
    except TimeoutError:
        return Health.DOWN, f"It did not answer within {_CHECK_SECONDS:g} seconds."
    except ToolError as error:
        return Health.DOWN, str(error)
    except Exception as error:
        log.warning("integration_check_failed", error=type(error).__name__)
        return Health.DOWN, f"The check failed ({type(error).__name__})."


_WORST: tuple[State, ...] = ("error", "needs_setup", "starting", "degraded", "live")


@dataclass(frozen=True, slots=True)
class ProcessState:
    process: ProcessName
    state: State
    detail: str
    checked_at: datetime | None


def per_process(
    spec: AnySpec, switch: Switch, reports: Sequence[IntegrationStatusRow], at: datetime
) -> list[ProcessState]:
    """The worst report of each process that this integration needs."""
    found = []
    for process in spec.processes:
        fresh = [
            row
            for row in reports
            if (row.id, row.process) == (spec.id, process)
            and at - row.checked_at < timedelta(seconds=4 * POLL_SECONDS)
        ]
        if not fresh:
            words = f"The {process} process isn't running."
            state: State = "degraded" if switch.on else "off"
            found.append(ProcessState(process, state, words, None))
            continue
        states = [_of(row, switch) for row in fresh]
        found.append(min(states, key=lambda one: _rank(one.state)))
    return found


def _of(row: IntegrationStatusRow, switch: Switch) -> ProcessState:
    state: State = row.state  # type: ignore[assignment]  # only _report writes it
    process: ProcessName = row.process  # type: ignore[assignment]
    if row.revision != switch.revision or (state == "off") is switch.on:
        words = "Has not taken over the newest change yet."
        return ProcessState(process, "starting", words, row.checked_at)
    return ProcessState(process, state, row.detail, row.checked_at)


def _rank(state: State) -> int:
    return _WORST.index(state) if state in _WORST else len(_WORST)


def overall(switch: Switch, processes: Sequence[ProcessState]) -> ProcessState | None:
    """The process that decides the state on the screen: live only when each of them is."""
    return min(processes, key=lambda one: _rank(one.state)) if switch.on else None
