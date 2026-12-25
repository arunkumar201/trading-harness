"""One run of a goal, in the worker: read, write a report, save it.

It runs as the goal's owner with the rights of a viewer, and never counts as a person at the screen.
Which tools it may use is decided in ``auth.roles`` and checked twice in code, whatever the model
asks for: when a turn takes a call (``chat.turn``), and in the runner that this module gives it.
Slash commands are never read here, so they are only words.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import structlog
from harness.tools import Tool, ToolError, ToolResult
from sqlalchemy import select, update
from sqlalchemy.dialects import postgresql, sqlite

from harness_api.audit import Audit
from harness_api.auth.roles import refusal
from harness_api.billing import Billing, Meter
from harness_api.chat.agent import Agent
from harness_api.chat.gate import TurnGate
from harness_api.chat.plain import tidy
from harness_api.chat.script import footer
from harness_api.chat.turn import Call, Turn
from harness_api.context import Caller, Role, acting_as, caller
from harness_api.db import (
    GoalRow,
    GoalRunRow,
    OrganisationRow,
    Sessions,
    UserRow,
    WatchlistRow,
    is_database_down,
)
from harness_api.goals import new_run
from harness_api.http import ApiError
from harness_api.runner import ToolRunner
from harness_api.tenancy import current_organisation
from harness_api.worker.runner import Run

log = structlog.get_logger("harness_api.goals")

RULES = """

This is a report that the person asked for in advance. Nobody is here to answer, and these rules win over the ones above:
- Do what the goal asks and write one report that stands on its own. Start with what matters most.
- If an earlier report is above, say what changed since then.
- You can only read. You can't draft, place or cancel an order, test a strategy or start research, so don't offer it.
- If the goal is about alerts or the watchlist, you may suggest a change with propose_alert or propose_watchlist_change. It waits on a card.
- Don't ask a question. If something can't be read, say so in one line and go on."""  # noqa: E501

NO_MODEL = (
    "No AI model is connected, so this is a fixed summary and not an answer to the words of your "
    "goal."
)
FAILED = "The assistant ran into a problem. It tries again at the next time."
_NOT_NOW = "This login can't run goals now."
_WATCHED = 50
_WATCHED_PLAIN = 20
_EARLIER_CHARS = 4000


class GoalTools(ToolRunner):
    """Offers and runs only what ``roles`` lets a goal use."""

    def tools(self) -> list[Tool]:
        return [tool for tool in super().tools() if refusal(_GOAL, tool) is None]

    async def run(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        if (why := refusal(_GOAL, self.registry.get(name))) is not None:
            raise ToolError(why)
        return await super().run(name, arguments)


_GOAL = Caller("goal", role=Role.VIEWER)


class GoalRuns:
    def __init__(
        self,
        sessions: Sessions,
        audit: Audit,
        billing: Billing,
        tools: GoalTools,
        make_agent: Callable[[frozenset[str]], Awaitable[Agent]] | None,
        *,
        tools_off: Callable[[], Awaitable[frozenset[str]]],
        seconds: float,
        needs_two_step: Callable[[Role], bool],
        owner_allowed: Callable[[], Awaitable[bool]],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """``make_agent`` is None without an AI model. ``seconds`` is the most one run takes."""
        self._sessions = sessions
        self._audit = audit
        self._billing = billing
        self._tools = tools
        self._make_agent = make_agent
        self._tools_off = tools_off
        self._seconds = seconds
        self._needs_two_step = needs_two_step
        self._owner_allowed = owner_allowed
        self._clock = clock

    async def job(self, run: Run) -> None:
        """The runner has made us act for the organisation of the goal, and for nobody in it."""
        goal_id, run_id = run.payload["goal"], run.payload["run"]
        found = await self._allowed(goal_id, scheduled=run.payload["scheduled"])
        if found is None:
            await self._write(run_id, status="failed", error=_NOT_NOW, finished_at=self._clock())
            log.info("goal_skipped", goal=goal_id)
            return
        goal, who = found
        if not await self._begin(run_id, goal_id, scheduled=run.payload["scheduled"]):
            return  # done before: its worker died after the report was saved
        with acting_as(who):
            turn, failure = await self._report(goal, run_id)
            async with self._sessions.begin() as session:
                status = "done" if failure is None else "failed"
                await self._audit.add(session, "goal.run", target=goal_id, after={"status": status})
                await session.execute(
                    update(GoalRunRow)
                    .where(GoalRunRow.id == run_id)
                    .values(
                        status=status,
                        report=turn.text.replace("\0", ""),
                        tool_calls=turn.tool_calls,
                        error=failure,
                        finished_at=self._clock(),
                    )
                )

    async def _allowed(self, goal_id: str, *, scheduled: bool) -> tuple[GoalRow, Caller] | None:
        """The goal and whom to run it as. None: gone, paused, or its owner may not have goals."""
        async with self._sessions() as session:
            goal: GoalRow | None = await session.get(GoalRow, goal_id)
            organisation = await session.get(OrganisationRow, current_organisation())
            if goal is None or organisation is None or organisation.suspended_at is not None:
                return None
            if scheduled and goal.paused_at is not None:
                return None
            name = ""
            if goal.user_id is None and not await self._owner_allowed():
                return None
            if goal.user_id is not None:
                # Only these columns: the worker's own database login may read no others.
                user = (
                    await session.execute(
                        select(
                            UserRow.name,
                            UserRow.role,
                            UserRow.disabled_at,
                            UserRow.must_change_password,
                            UserRow.operator,
                            UserRow.totp_enabled_at,
                        ).where(UserRow.id == goal.user_id)
                    )
                ).one_or_none()
                if user is None or user.disabled_at is not None or user.must_change_password:
                    return None
                role = Role(user.role)
                if not role.covers(Role.TRADER):  # as for making one
                    return None
                must = user.operator or self._needs_two_step(role)
                if must and user.totp_enabled_at is None:
                    return None
                name = user.name
        who = Caller(
            "goal",
            role=Role.VIEWER,
            user=name,
            user_id=goal.user_id or "",
            organisation_id=goal.organisation_id,
        )
        return goal, who

    async def _begin(self, run_id: str, goal_id: str, *, scheduled: bool) -> bool:
        """Mark it as running. False when it has ended already."""
        now = self._clock()
        if scheduled:
            async with self._sessions.begin() as session:
                on_postgres = session.get_bind().dialect.name == "postgresql"
                add = postgresql.insert if on_postgres else sqlite.insert
                row = new_run(run_id, goal_id, now, scheduled=True)
                await session.execute(add(GoalRunRow).values(row).on_conflict_do_nothing())
        return await self._write(run_id, status="running", started_at=now)

    async def _write(self, run_id: str, **values: Any) -> bool:
        """Only to a run that has not ended."""
        async with self._sessions.begin() as session:
            written = await session.scalar(
                update(GoalRunRow)
                .where(GoalRunRow.id == run_id, GoalRunRow.status.in_(("waiting", "running")))
                .values(**values)
                .returning(GoalRunRow.id)
                .execution_options(synchronize_session=False)
            )
        return written is not None

    async def _report(self, goal: GoalRow, run_id: str) -> tuple[Turn, str | None]:
        """What it wrote and did, and why it failed if it did."""
        watched, earlier = await self._context(goal)
        listed = ", ".join(watched[:_WATCHED]) or "empty"
        turn = Turn(
            f"{goal.text}\n\n(My watchlist: {listed})",
            self._tools,
            # Reads the person's own words only. It never sees an order: the tool is refused first.
            TurnGate(goal.text, {}),
            lambda event, data: None,
        )
        try:
            if self._make_agent is not None:
                await self._billing.check_ai()
            async with self._billing.use(Meter.ASSISTANT_MESSAGES):
                pass  # counted when it starts, as a message in the chat is
            turn.off = await self._tools_off()
            async with asyncio.timeout(self._seconds):
                if self._make_agent is None:
                    await _summary(turn, watched)
                else:
                    history = [("user", goal.text), ("assistant", earlier)] if earlier else []
                    agent = await self._make_agent(turn.off)
                    await agent.run(turn, history)
        except TimeoutError:
            return turn, f"This took longer than {self._seconds:g} seconds, so it was stopped."
        except Exception as error:
            if is_database_down(error):
                raise  # nothing can be saved now, so the job runs again later
            if isinstance(error, ApiError) and error.code == "plan_limit":
                return turn, error.message
            log.exception("goal_run_failed", goal=goal.id, run=run_id)
            return turn, FAILED
        return turn, None

    async def _context(self, goal: GoalRow) -> tuple[list[str], str]:
        """The watchlist and the last report."""
        async with self._sessions() as session:
            watched = await session.scalar(
                select(WatchlistRow.symbols).where(WatchlistRow.owner == caller().user_id)
            )
            earlier = await session.scalar(
                select(GoalRunRow.report)
                .where(GoalRunRow.goal_id == goal.id, GoalRunRow.status == "done")
                .order_by(GoalRunRow.finished_at.desc())
                .limit(1)
            )
        return watched or [], (earlier or "")[:_EARLIER_CHARS]


async def _summary(turn: Turn, watched: list[str]) -> None:
    """With no AI model: the same reads each time, in the words of the tools."""
    quotes = [("get_quote", {"symbol": symbol}) for symbol in watched[:_WATCHED_PLAIN]]
    asked: list[tuple[str, str, dict[str, Any]]] = [
        ("The market", "get_market_overview", {}),
        ("Stock leads", "get_daily_leads", {}),
        *(("Your watchlist", name, arguments) for name, arguments in quotes),
        ("Your brokers", "get_broker_holdings", {}),
        ("Your paper account", "get_paper_account", {}),
    ]
    outcomes = await turn.run_all([Call(uuid.uuid4().hex, name, args) for _, name, args in asked])
    empty = [] if watched else ["- It is empty, or was never saved."]
    parts: dict[str, list[str]] = {"The market": [], "Stock leads": [], "Your watchlist": empty}
    for (heading, _, _), outcome in zip(asked, outcomes, strict=True):
        said = tidy(outcome.summary) if isinstance(outcome, ToolResult) else str(outcome)
        parts.setdefault(heading, []).append(f"- {said}")
    if len(watched) > _WATCHED_PLAIN:
        rest = len(watched) - _WATCHED_PLAIN
        parts["Your watchlist"].append(f"- {rest} more are not listed here.")
    read = [outcome for outcome in outcomes if isinstance(outcome, ToolResult)]
    sections = ["\n".join([f"**{heading}**", "", *lines]) for heading, lines in parts.items()]
    turn.say("\n\n".join(part for part in (NO_MODEL, *sections, footer(read)) if part))
