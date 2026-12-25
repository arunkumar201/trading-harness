"""Research runs in SQLite or PostgreSQL. The table is both the record and the work queue."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    ColumnElement,
    DateTime,
    Dialect,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    TypeDecorator,
    case,
    false,
    func,
    insert,
    or_,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from harness_research.store_interface import Isolation, QueueFull
from harness_research.types import (
    Heartbeat,
    Report,
    RunRecord,
    RunRequest,
    RunStatus,
    StepEvent,
    StepState,
)

_CREATE_LOCK = 7_203_115  # any number no other advisory lock in the database uses


class UtcDateTime(TypeDecorator[datetime]):
    """SQLite drops time zones, so store UTC and put the zone back on the way out."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return None if value is None else value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


JsonColumn = JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")

metadata = MetaData()

runs = Table(
    "research_runs",
    metadata,
    Column("id", String(32), primary_key=True),
    # Who asked. ``owner`` below is the worker that holds the run.
    Column("requested_by", String(32), nullable=False, server_default="owner"),
    Column("organisation_id", String(32), nullable=False, server_default="default"),
    Column("symbol", String(32), nullable=False),
    Column("question", String(300), nullable=False),
    Column("depth", String(16), nullable=False, server_default="standard"),
    Column("status", String(16), nullable=False),
    Column("state", JsonColumn, nullable=False),
    Column("report", JsonColumn),
    Column("error", Text),
    Column("owner", String(200)),
    Column("lease_until", UtcDateTime),
    Column("attempts", Integer, nullable=False),
    Column("cancel_requested", Boolean, nullable=False),
    Column("created_at", UtcDateTime, nullable=False, index=True),
    Column("updated_at", UtcDateTime, nullable=False),
)
_is_active = text("status IN ('queued', 'running')")
Index(
    "uq_research_runs_active_request",
    runs.c.requested_by,
    runs.c.symbol,
    runs.c.question,
    runs.c.depth,
    unique=True,
    sqlite_where=_is_active,
    postgresql_where=_is_active,
)

events = Table(
    "research_events",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("organisation_id", String(32), nullable=False, server_default="default"),
    Column(
        "run_id", String(32), ForeignKey("research_runs.id", ondelete="CASCADE"), nullable=False
    ),
    Column("step", String(32), nullable=False),
    Column("state", String(16), nullable=False),
    Column("detail", String(300), nullable=False),
    Column("at", UtcDateTime, nullable=False),
    Index("ix_research_events_run", "run_id", "id"),
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _without_nul(value: Any) -> Any:
    """Drop NUL characters: PostgreSQL can't store them, and fetched web text may hold some."""
    if isinstance(value, str):
        return value.replace("\0", "")
    if isinstance(value, dict):
        return {_without_nul(key): _without_nul(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_without_nul(item) for item in value]
    return value


def _record(row: Mapping[Any, Any]) -> RunRecord:
    request = {"symbol": row["symbol"], "question": row["question"], "depth": row["depth"]}
    return RunRecord.model_validate({**row, "request": request})


class SqlRunStore:
    """A :class:`~harness_research.store_interface.RunStore` on SQLAlchemy.

    Leases compare times from ``clock``, so workers on several machines need synced clocks.
    Writes are fenced by ``owner``, so every worker needs a name no other worker has.
    """

    def __init__(
        self,
        engine: AsyncEngine,
        clock: Callable[[], datetime] = _utc_now,
        *,
        isolation: Isolation | None = None,
    ) -> None:
        self._engine = engine
        self._clock = clock
        self._isolation = isolation or Isolation()

    def _ours(self) -> ColumnElement[bool]:
        return runs.c.organisation_id == self._isolation.organisation()

    @asynccontextmanager
    async def _begin(self) -> AsyncIterator[AsyncConnection]:
        """Every transaction starts here, so that none forgets to say whose it is."""
        async with self._engine.begin() as connection:
            await self._isolation.enter(connection)
            yield connection

    async def create_tables(self) -> None:
        """For tests and single-process use. The app creates the table with a migration."""
        async with self._engine.begin() as connection:
            await connection.run_sync(metadata.create_all)

    @asynccontextmanager
    async def _write_first(self) -> AsyncIterator[AsyncConnection]:
        """A transaction that is safe to read and then write in.

        SQLite allows one writer at a time. An UPDATE that matches nothing takes that place
        before the first read, so what is read can't change before the write.
        """
        async with self._begin() as connection:
            if connection.dialect.name == "sqlite":
                await connection.execute(update(runs).where(false()).values(attempts=0))
            yield connection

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
        wanted = {
            **_without_nul(request.model_dump()),
            "requested_by": requested_by,
            "organisation_id": self._isolation.organisation(),
        }
        async with self._write_first() as connection:
            if connection.dialect.name == "postgresql":
                # One create at a time, or two could both count the last free place as theirs.
                await connection.execute(select(func.pg_advisory_xact_lock(_CREATE_LOCK)))
            now = self._clock()
            existing = (
                await connection.execute(select(runs).filter_by(**wanted).where(_is_active))
            ).mappings()
            if row := existing.first():
                if row["cancel_requested"]:
                    raise QueueFull("That research is still stopping. Try again in a moment.")
                return _record(row), False

            count = select(func.count()).select_from(runs).where(self._ours())
            active = count.where(_is_active)
            if max_active_all and (await connection.scalar(active) or 0) >= max_active_all:
                raise QueueFull("The researchers are busy. Try again in a few minutes.")
            mine = runs.c.requested_by == requested_by
            if (await connection.scalar(active.where(mine)) or 0) >= max_active:
                raise QueueFull(
                    f"{max_active} research runs are already waiting or running. "
                    "Try again when one has finished."
                )
            midnight = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
            today = await connection.scalar(count.where(mine, runs.c.created_at >= midnight))
            if (today or 0) >= max_per_day:
                raise QueueFull(
                    f"Today's limit of {max_per_day} research runs is used up. "
                    "It resets at 00:00 UTC."
                )
            created = await connection.execute(
                insert(runs)
                .values(
                    id=uuid4().hex,
                    **wanted,
                    status=RunStatus.QUEUED.value,
                    state={
                        **({"trace_id": trace_id} if trace_id else {}),
                        **({"skip": list(skip)} if skip else {}),
                    },
                    attempts=0,
                    cancel_requested=False,
                    created_at=now,
                    updated_at=now,
                )
                .returning(runs)
            )
            return _record(created.mappings().one()), True

    async def get(self, run_id: str, *, requested_by: str | None = None) -> RunRecord | None:
        wanted = select(runs).where(runs.c.id == run_id, self._ours(), *_asked_by(requested_by))
        async with self._begin() as connection:
            found = await connection.execute(wanted)
            row = found.mappings().first()
        return None if row is None else _record(row)

    async def list_recent(
        self, limit: int = 20, *, requested_by: str | None = None
    ) -> list[RunRecord]:
        newest = (
            select(runs)
            .where(self._ours(), *_asked_by(requested_by))
            .order_by(runs.c.created_at.desc(), runs.c.id.desc())
            .limit(limit)
        )
        async with self._begin() as connection:
            return [_record(row) for row in (await connection.execute(newest)).mappings()]

    async def claim(
        self, owner: str, *, lease_seconds: float, max_attempts: int = 3
    ) -> RunRecord | None:
        lease = _lease(lease_seconds)
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        # The next one of any customer. The service then works on it as that customer.
        with self._isolation.everyone():
            return await self._claim(owner, lease, max_attempts)

    async def _claim(self, owner: str, lease: timedelta, max_attempts: int) -> RunRecord | None:
        async with self._write_first() as connection:
            now = self._clock()
            others = runs.alias()
            running = (
                select(func.count())
                .select_from(others)
                .where(
                    others.c.organisation_id == runs.c.organisation_id,
                    others.c.status == "running",
                    others.c.lease_until > now,
                )
                .correlate(runs)
                .scalar_subquery()
            )
            # PostgreSQL locks the row it picks and skips rows other claimers hold.
            # SQLite leaves the FOR UPDATE out: there this is the only writer.
            oldest = (
                select(runs)
                .where(
                    runs.c.status.in_(("queued", "running")),
                    or_(runs.c.status == "queued", runs.c.lease_until <= now),
                )
                # Whoever has the least running goes first, so that nobody holds up the others.
                .order_by(running, runs.c.created_at, runs.c.id)
                .limit(1)
                .with_for_update(skip_locked=True, of=runs)
            )
            while row := (await connection.execute(oldest)).mappings().first():
                values: dict[str, Any]
                if row["cancel_requested"]:
                    values = {"status": RunStatus.CANCELLED.value, "lease_until": None}
                elif row["attempts"] >= max_attempts:
                    values = {
                        "status": RunStatus.FAILED.value,
                        "lease_until": None,
                        "error": f"The research stopped {row['attempts']} times before it could "
                        "finish, so it was not tried again.",
                    }
                else:
                    values = {
                        "status": RunStatus.RUNNING.value,
                        "lease_until": now + lease,
                        "owner": owner,
                        "attempts": row["attempts"] + 1,
                    }
                changed = await connection.execute(
                    update(runs)
                    .where(runs.c.id == row["id"])
                    .values(**values, updated_at=now)
                    .returning(runs)
                )
                record = _record(changed.mappings().one())
                if record.status is RunStatus.RUNNING:
                    return record
        return None

    async def heartbeat(self, run_id: str, owner: str, *, lease_seconds: float) -> Heartbeat:
        lease_until = self._clock() + _lease(lease_seconds)
        row = await self._write_as(run_id, owner, lease_until=lease_until)
        if row is None:
            return "lost"
        return "cancel" if row["cancel_requested"] else "ok"

    async def save_state(self, run_id: str, owner: str, state: dict[str, Any]) -> bool:
        return await self._write_as(run_id, owner, state=_without_nul(state)) is not None

    async def add_step(
        self, run_id: str, owner: str, step: str, state: StepState, detail: str = ""
    ) -> bool:
        held = select(runs.c.id).where(
            runs.c.id == run_id, runs.c.owner == owner, runs.c.status == "running"
        )
        async with self._write_first() as connection:
            if await connection.scalar(held.with_for_update()) is None:
                return False
            await connection.execute(
                insert(events).values(
                    organisation_id=self._isolation.organisation(),
                    run_id=run_id,
                    step=step,
                    state=state,
                    detail=_without_nul(detail)[:300],
                    at=self._clock(),
                )
            )
        return True

    async def steps(self, run_id: str, *, after: int = 0) -> list[StepEvent]:
        wanted = (
            select(events)
            .where(
                events.c.organisation_id == self._isolation.organisation(),
                events.c.run_id == run_id,
                events.c.id > after,
            )
            .order_by(events.c.id)
        )
        async with self._begin() as connection:
            rows = (await connection.execute(wanted)).mappings()
            return [StepEvent.model_validate(dict(row)) for row in rows]

    async def finish(
        self,
        run_id: str,
        owner: str,
        status: RunStatus,
        *,
        report: Report | None = None,
        error: str | None = None,
    ) -> bool:
        if not status.finished:
            raise ValueError(f"{status.value} is not an end status")
        row = await self._write_as(
            run_id,
            owner,
            status=status.value,
            report=None if report is None else _without_nul(report.model_dump(mode="json")),
            error=_without_nul(error),
            lease_until=None,
        )
        return row is not None

    async def cancel(self, run_id: str, *, requested_by: str | None = None) -> RunRecord | None:
        # One statement, so a claim can't slip in between a look at the status and the write.
        ended = case((runs.c.status == "queued", RunStatus.CANCELLED.value), else_=runs.c.status)
        async with self._begin() as connection:
            await connection.execute(
                update(runs)
                .where(runs.c.id == run_id, self._ours(), _is_active, *_asked_by(requested_by))
                .values(status=ended, cancel_requested=True, updated_at=self._clock())
            )
        return await self.get(run_id, requested_by=requested_by)

    async def _write_as(self, run_id: str, owner: str, **values: Any) -> Mapping[Any, Any] | None:
        """Write only if ``owner`` holds the run: check and write are one statement."""
        async with self._begin() as connection:
            changed = await connection.execute(
                update(runs)
                .where(
                    runs.c.id == run_id,
                    self._ours(),
                    runs.c.owner == owner,
                    runs.c.status == "running",
                )
                .values(**values, updated_at=self._clock())
                .returning(runs.c.cancel_requested)
            )
            return changed.mappings().first()


def _asked_by(person: str | None) -> list[ColumnElement[bool]]:
    return [] if person is None else [runs.c.requested_by == person]


def _lease(seconds: float) -> timedelta:
    if seconds <= 0:
        raise ValueError("lease_seconds must be more than 0")
    return timedelta(seconds=seconds)
