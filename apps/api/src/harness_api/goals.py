"""Goals: what a person wants the assistant to look at each day or week, until a last day.

A goal is a saved record and no agent that runs for ever. The worker looks which goals are due and
queues one run for each (``due``). ``goal_runs`` does the run, with tools that only read.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from harness.calendar import IST
from sqlalchemy import String, cast, delete, func, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import Audit
from harness_api.chat.commands import is_command
from harness_api.context import Caller, caller
from harness_api.db import GoalRow, GoalRunRow, OrganisationRow, Sessions
from harness_api.http import ApiError
from harness_api.tenancy import across
from harness_api.worker.queue import JobQueue, NewJob

KIND = "goal"
MOST_ACTIVE = 5
MOST_DAYS = 90
# A worker that was off runs what it missed, but no evening's report in the next afternoon.
_LATE = timedelta(hours=6)
# A run that is not done by then never will be: no worker took it, or each one that did has died.
_GIVEN_UP = timedelta(hours=1)
_UNFINISHED = ("waiting", "running")
_NEVER_DONE = "It didn't finish. Run it again, or wait for the next time."
_SHOWN = (
    GoalRunRow.id,
    GoalRunRow.goal_id,
    GoalRunRow.scheduled,
    GoalRunRow.status,
    GoalRunRow.error,
    GoalRunRow.created_at,
    GoalRunRow.started_at,
    GoalRunRow.finished_at,
)


class Goals:
    """All of it is about the caller, but ``due``."""

    def __init__(
        self,
        sessions: Sessions,
        audit: Audit,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sessions = sessions
        self._audit = audit
        self._clock = clock

    async def view(self) -> dict[str, Any]:
        mine = GoalRow.owner_id == caller().owner
        async with self._sessions() as session:
            goals = list(
                await session.scalars(select(GoalRow).where(mine).order_by(GoalRow.created_at))
            )
            # shortcut: reads a line for every run, at most a few hundred for one person; ask only
            # for the newest of each goal when that gets slow.
            runs = await session.execute(
                select(*_SHOWN)
                .join(GoalRow, GoalRow.id == GoalRunRow.goal_id)
                .where(mine)
                .order_by(GoalRunRow.created_at, GoalRunRow.id)
            )
            newest = {row.goal_id: row for row in runs}
        now = self._clock()
        return {
            "goals": [self._goal(goal, newest.get(goal.id), now) for goal in goals],
            "most_active": MOST_ACTIVE,
        }

    async def create(self, text: str, at: str, weekdays: list[int], ends_on: date) -> None:
        who = _person()
        now = self._clock()
        today = now.astimezone(IST).date()
        _check_asked(text, ends_on, today)
        goal = {
            "id": uuid.uuid4().hex,
            "owner_id": who.owner,
            "user_id": who.user_id or None,
            "text": text,
            "at": at,
            **_days(weekdays),
            "ends_on": ends_on,
            "created_at": now,
            "active_since": now,
        }
        async with self._sessions.begin() as session:
            # The audit row comes first and keeps two of these from running at once. Everyone in
            # the organisation may read it, so it doesn't say what the goal is.
            when = {"at": at, "weekdays": weekdays, "ends_on": ends_on}
            await self._audit.add(session, "goal.create", target=str(goal["id"]), after=when)
            await self._check_room(session, today)
            await session.execute(insert(GoalRow).values(goal))

    async def edit(
        self, goal_id: str, text: str, at: str, weekdays: list[int], ends_on: date
    ) -> None:
        _person()
        now = self._clock()
        today = now.astimezone(IST).date()
        async with self._sessions.begin() as session:
            when = {"at": at, "weekdays": weekdays, "ends_on": ends_on}
            await self._audit.add(session, "goal.change", target=goal_id, after=when)
            goal = await _mine(session, goal_id)  # first: another's goal is not there at all
            _check_asked(text, ends_on, today)
            over = goal.ends_on < today
            if over and goal.paused_at is None:
                await self._check_room(session, today)  # it takes a place again
            values = {"text": text, "at": at, "ends_on": ends_on, **_days(weekdays)}
            # A new time must not run for one that has passed already.
            if over or (at, sorted(set(weekdays))) != (goal.at, days_of(goal)):
                values["active_since"] = now
            await session.execute(update(GoalRow).where(GoalRow.id == goal_id).values(values))

    async def pause(self, goal_id: str, paused: bool) -> None:
        _person()
        now = self._clock()
        async with self._sessions.begin() as session:
            await self._audit.add(session, "goal.change", target=goal_id, after={"paused": paused})
            goal = await _mine(session, goal_id)
            if paused == (goal.paused_at is not None):
                return
            if not paused:
                today = now.astimezone(IST).date()
                _check_not_over(goal, today)
                await self._check_room(session, today)
            values = {"paused_at": now} if paused else {"paused_at": None, "active_since": now}
            await session.execute(update(GoalRow).where(GoalRow.id == goal_id).values(values))

    async def delete(self, goal_id: str) -> None:
        """Its reports go with it."""
        _person()
        async with self._sessions.begin() as session:
            await self._audit.add(session, "goal.delete", target=goal_id)
            await _mine(session, goal_id)
            await session.execute(delete(GoalRow).where(GoalRow.id == goal_id))

    async def run_now(self, goal_id: str) -> None:
        """Queue one more run. The worker does it, as it does those of the clock."""
        _person()
        now = self._clock()
        run_id = uuid.uuid4().hex
        async with self._sessions.begin() as session:
            await self._audit.add(session, "goal.run_now", target=goal_id)
            _check_not_over(await _mine(session, goal_id), now.astimezone(IST).date())
            at_work = await session.scalar(
                select(GoalRunRow.id)
                .where(
                    GoalRunRow.goal_id == goal_id,
                    GoalRunRow.status.in_(_UNFINISHED),
                    func.coalesce(GoalRunRow.started_at, GoalRunRow.created_at) > now - _GIVEN_UP,
                )
                .limit(1)
            )
            if at_work is not None:
                raise ApiError(409, "conflict", "This goal is being run already.")
            await session.execute(insert(GoalRunRow).values(new_run(run_id, goal_id, now)))
        await JobQueue.ours(self._sessions).add(
            NewJob(f"{KIND}-now:{run_id}", KIND, _payload(goal_id, run_id, scheduled=False))
        )

    async def runs(self, goal_id: str) -> dict[str, Any]:
        """Newest first."""
        now = self._clock()
        async with self._sessions() as session:
            await _mine(session, goal_id)
            rows = await session.execute(
                select(*_SHOWN)
                .where(GoalRunRow.goal_id == goal_id)
                .order_by(GoalRunRow.created_at.desc(), GoalRunRow.id)
                .limit(100)
            )
            return {"runs": [_run(row, now) for row in rows]}

    async def run(self, goal_id: str, run_id: str) -> dict[str, Any]:
        async with self._sessions() as session:
            await _mine(session, goal_id)
            row = await session.scalar(
                select(GoalRunRow).where(GoalRunRow.id == run_id, GoalRunRow.goal_id == goal_id)
            )
        if row is None:
            raise ApiError(404, "not_found", "There is no report with that id.")
        return {**_run(row, self._clock()), "report": row.report, "tool_calls": row.tool_calls}

    # --- the clock ------------------------------------------------------------------------------

    async def due(self, now: datetime) -> list[NewJob]:
        """A run for each goal whose time has come, in every organisation that is not suspended.

        A goal gives the same job for the whole day, and the queue takes each job once.
        """
        now = now.astimezone(IST)
        jobs: list[NewJob] = []
        for day in (now.date() - timedelta(days=1), now.date()):
            first = max(now - _LATE, datetime.combine(day, time.min, IST))
            last = min(now, datetime.combine(day, time.max, IST))
            if first > last:
                continue
            days = func.coalesce(GoalRow.weekdays, cast(GoalRow.weekday, String))
            query = select(
                GoalRow.id, GoalRow.organisation_id, GoalRow.at, GoalRow.active_since
            ).where(
                GoalRow.paused_at.is_(None),
                GoalRow.ends_on >= day,
                or_(days.is_(None), days.contains(str(day.weekday()))),
                GoalRow.at.between(f"{first:%H:%M}", f"{last:%H:%M}"),
                GoalRow.organisation_id.in_(
                    select(OrganisationRow.id).where(OrganisationRow.suspended_at.is_(None))
                ),
            )
            with across("goals"):
                async with self._sessions() as session:
                    found = (await session.execute(query)).all()
            for goal in found:
                if _slot(day, goal.at) < goal.active_since:
                    continue
                key = f"{KIND}:{goal.id}:{day}"
                run_id = uuid.uuid5(uuid.NAMESPACE_OID, key).hex  # so the day has one report
                payload = _payload(goal.id, run_id, scheduled=True)
                jobs.append(NewJob(key, KIND, payload, organisation_id=goal.organisation_id))
        return jobs

    # --- inside ---------------------------------------------------------------------------------

    async def _check_room(self, session: AsyncSession, today: date) -> None:
        active = await session.scalar(
            select(func.count())
            .select_from(GoalRow)
            .where(
                GoalRow.owner_id == caller().owner,
                GoalRow.paused_at.is_(None),
                GoalRow.ends_on >= today,
            )
        )
        if (active or 0) >= MOST_ACTIVE:
            raise ApiError(
                409, "conflict", f"Pause or delete a goal first. {MOST_ACTIVE} at once is the most."
            )

    def _goal(self, goal: GoalRow, newest: Any, now: datetime) -> dict[str, Any]:
        over = goal.ends_on < now.astimezone(IST).date()
        state = "ended" if over else "paused" if goal.paused_at else "active"
        return {
            "id": goal.id,
            "text": goal.text,
            "at": goal.at,
            "weekdays": days_of(goal),
            "ends_on": goal.ends_on,
            "created_at": goal.created_at,
            "state": state,
            "next_run_at": next_run(goal, now) if state == "active" else None,
            "newest_run": _run(newest, now) if newest is not None else None,
        }


def next_run(goal: GoalRow, now: datetime) -> datetime | None:
    """The next time by the clock, or None when the last day comes first."""
    today = now.astimezone(IST).date()
    for day in (today + timedelta(days=n) for n in range(8)):
        if day > goal.ends_on:
            break
        on = not (days := days_of(goal)) or day.weekday() in days
        if on and (slot := _slot(day, goal.at)) > now:
            return slot
    return None


def days_of(goal: GoalRow) -> list[int]:
    """The weekdays it runs on, 0 for Monday. Empty: every day."""
    if goal.weekdays is not None:
        return [int(day) for day in goal.weekdays]
    return [] if goal.weekday is None else [goal.weekday]


def _days(weekdays: list[int]) -> dict[str, Any]:
    days = sorted(set(weekdays))
    if len(days) == 7:
        days = []
    return {
        "weekday": days[0] if len(days) == 1 else None,
        "weekdays": "".join(map(str, days)) or None,
    }


def _check_asked(text: str, ends_on: date, today: date) -> None:
    if is_command(text):
        raise ApiError(422, "invalid_request", "Write the goal in words. Commands don't work.")
    if not today <= ends_on <= today + timedelta(days=MOST_DAYS):
        raise ApiError(
            422, "invalid_request", f"Choose a last day within {MOST_DAYS} days from today."
        )


def new_run(run_id: str, goal_id: str, now: datetime, *, scheduled: bool = False) -> dict[str, Any]:
    return {
        "id": run_id,
        "goal_id": goal_id,
        "scheduled": scheduled,
        "status": "waiting",
        "report": "",
        "tool_calls": [],
        "created_at": now,
    }


def _payload(goal_id: str, run_id: str, *, scheduled: bool) -> dict[str, Any]:
    return {"goal": goal_id, "run": run_id, "scheduled": scheduled}


def _slot(day: date, at: str) -> datetime:
    return datetime.combine(day, time.fromisoformat(at), IST)


def _run(row: Any, now: datetime) -> dict[str, Any]:
    status, error = row.status, row.error
    if status in _UNFINISHED and (row.started_at or row.created_at) <= now - _GIVEN_UP:
        status, error = "failed", _NEVER_DONE
    return {
        "id": row.id,
        "scheduled": row.scheduled,
        "status": status,
        "error": error,
        "created_at": row.created_at,
        "finished_at": row.finished_at,
    }


def _check_not_over(goal: GoalRow, today: date) -> None:
    if goal.ends_on < today:
        raise ApiError(409, "conflict", "This goal has ended. Make a new one.")


async def _mine(session: AsyncSession, goal_id: str) -> GoalRow:
    goal: GoalRow | None = await session.scalar(
        select(GoalRow).where(GoalRow.id == goal_id, GoalRow.owner_id == caller().owner)
    )
    if goal is None:
        raise ApiError(404, "not_found", "There is no goal with that id.")
    return goal


def _person() -> Caller:
    """A script, the chat or a goal itself makes and changes none."""
    who = caller()
    if not who.is_person:
        raise ApiError(403, "forbidden", "Only a person who is logged in can do this.")
    return who
