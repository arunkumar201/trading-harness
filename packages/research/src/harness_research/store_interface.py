"""Where runs are kept. It is also the work queue, so a lost Redis loses no run."""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import AbstractContextManager, nullcontext
from typing import Any, Protocol

from harness.tools import ToolError
from sqlalchemy.ext.asyncio import AsyncConnection

from harness_research.types import (
    Heartbeat,
    Report,
    RunRecord,
    RunRequest,
    RunStatus,
    StepEvent,
    StepState,
)


class QueueFull(ToolError):
    """Too many runs are waiting, or the day's allowance is used up."""


class Isolation:
    """Whose runs a call is about, for an app with more than one customer. This one has only one.

    ``claim`` takes the oldest run of ``everyone``. Every other call reaches the runs of
    ``organisation`` alone.
    """

    def organisation(self) -> str:
        """The customer that the work of this moment is for."""
        return "default"

    async def enter(self, connection: AsyncConnection) -> None:
        """Called at the start of each transaction, to tell the database the same."""

    def everyone(self) -> AbstractContextManager[None]:
        """Around the search for the next run."""
        return nullcontext()

    def within(self, organisation: str) -> AbstractContextManager[None]:
        """Around the work on a run of ``organisation``."""
        return nullcontext()


class RunStore(Protocol):
    """``requested_by`` limits a call to the runs of one person: another's isn't found. None is for
    the worker, which serves everybody."""

    async def create(
        self,
        request: RunRequest,
        *,
        max_active: int,
        max_per_day: int,
        max_active_all: int | None = None,
        trace_id: str = "",
        requested_by: str = "",
        skip: Sequence[str] = (),
    ) -> tuple[RunRecord, bool]:
        """Queue a run. ``(record, False)`` when this person's same request is already queued or
        running.

        The first two limits are for this person, and ``max_active_all`` is for the whole
        organisation.
        A new run starts with ``trace_id`` and ``skip`` saved. Raises :class:`QueueFull`.
        """
        ...

    async def get(self, run_id: str, *, requested_by: str | None = None) -> RunRecord | None: ...

    async def list_recent(
        self, limit: int = 20, *, requested_by: str | None = None
    ) -> list[RunRecord]:
        """Newest first."""
        ...

    async def claim(
        self, owner: str, *, lease_seconds: float, max_attempts: int = 3
    ) -> RunRecord | None:
        """Take the oldest run that is queued, or running with a lapsed lease.

        A run already claimed ``max_attempts`` times is marked failed instead. A lapsed run that
        was asked to cancel is marked cancelled.
        """
        ...

    async def heartbeat(self, run_id: str, owner: str, *, lease_seconds: float) -> Heartbeat:
        """Extend the lease. ``lost`` means another worker owns the run now, or it has ended."""
        ...

    async def save_state(self, run_id: str, owner: str, state: dict[str, Any]) -> bool:
        """Store the checkpoint. False, and nothing written, if ``owner`` no longer holds it."""
        ...

    async def add_step(
        self, run_id: str, owner: str, step: str, state: StepState, detail: str = ""
    ) -> bool:
        """Add to the run's timeline. False, and nothing written, if ``owner`` lost the run."""
        ...

    async def steps(self, run_id: str, *, after: int = 0) -> list[StepEvent]:
        """The timeline, oldest first, from the event behind the one with the id ``after``."""
        ...

    async def finish(
        self,
        run_id: str,
        owner: str,
        status: RunStatus,
        *,
        report: Report | None = None,
        error: str | None = None,
    ) -> bool:
        """End the run. False, and nothing written, if ``owner`` no longer holds it."""
        ...

    async def cancel(self, run_id: str, *, requested_by: str | None = None) -> RunRecord | None:
        """A queued run ends at once. A running one is told to stop at its next heartbeat."""
        ...
