"""What every AI model call cost, by person and feature, and the caps that no call may pass.

``billing.ai.AiMeter`` writes here, and is the only one that does: it hangs on the model, so that
each call is held against these caps and against the organisation's AI budget at the same prices.

The month's cap is for each organisation: a call counts for the one that it is made for. The month
is the one of the budget, which starts at midnight in India. A person's day is in UTC.

The likely cost of a call is written down before it is made and corrected after. So calls made side
by side, here or in another process, can't pass a cap together, and a call cut off by a crash stays
counted. Money is in whole millionths of a dollar.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_UP, Decimal
from typing import Any

import structlog
from harness.calendar import IST
from harness.tools import ToolError
from sqlalchemy import ColumnElement, case, false, func, select, text, update

from harness_api.ai.caps import SWITCHES, Feature, SpendingSettings
from harness_api.context import IDEA_DESK, OWNER, caller
from harness_api.db import AiUsageRow, Sessions, UserRow
from harness_api.integrations.switches import Switches
from harness_api.telemetry import trace_id

log = structlog.get_logger("harness_api.ai")

MICROS = 1_000_000
_LOCK = 7_203_119  # any number no other advisory lock in the database uses
_WORDS: dict[Feature, str] = {
    "chat": "the assistant",
    "research": "AI research",
    "committee": "committee research",
}


_paying: ContextVar[tuple[Feature, str] | None] = ContextVar("harness_paying", default=None)


@contextmanager
def paid_by(feature: Feature, owner: str) -> Iterator[None]:
    """Every model call inside counts for this feature and this person."""
    token = _paying.set((feature, owner))
    try:
        yield
    finally:
        _paying.reset(token)


def who_pays() -> tuple[Feature, str]:
    """Outside of ``paid_by`` it is the chat of whoever is asking."""
    return _paying.get() or ("chat", caller().owner)


class CapReached(ToolError):
    """The next call could pass a cap, so it was not made."""


@dataclass(frozen=True, slots=True)
class Prices:
    """US dollars for a million tokens."""

    input_usd: Decimal
    output_usd: Decimal

    @classmethod
    def of(cls, input_usd: float, output_usd: float) -> Prices:
        return cls(Decimal(str(input_usd)), Decimal(str(output_usd)))

    def micros(self, input_tokens: int, output_tokens: int) -> int:
        # Dollars for a million tokens are millionths of a dollar for one.
        cost = input_tokens * self.input_usd + output_tokens * self.output_usd
        return int(cost.to_integral_value(ROUND_UP))


@dataclass(frozen=True, slots=True)
class Spent:
    """In millionths of a dollar."""

    mine_today: int
    ours_this_month: int


@dataclass(frozen=True, slots=True)
class UsageLine:
    day: str
    owner: str
    feature: Feature
    calls: int
    failed: int
    input_tokens: int
    output_tokens: int
    cost_micros: int


def _now() -> datetime:
    return datetime.now(UTC)


def _midnight(at: datetime) -> datetime:
    return at.replace(hour=0, minute=0, second=0, microsecond=0)


class Ledger:
    def __init__(
        self,
        sessions: Sessions,
        switches: Switches,
        prices: Prices,
        model: str,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._sessions = sessions
        self._switches = switches
        self.prices = prices
        self.model = model
        self._clock = clock

    def caps(self, feature: Feature) -> SpendingSettings:
        return self._switches.settings(SWITCHES[feature], SpendingSettings)

    async def check(self, feature: Feature, owner: str) -> None:
        """Raises :class:`CapReached` when nothing is left, before any work is started."""
        self._refuse_over(feature, await self.spent(feature, owner), 1)

    async def reserve(
        self, feature: Feature, owner: str, input_tokens: int, output_tokens: int
    ) -> str:
        """Set the likely cost aside and return its id. Raises :class:`CapReached`."""
        cost = self.prices.micros(input_tokens, output_tokens)
        async with self._sessions.begin() as session:
            # One at a time, or two could both take what is left.
            if session.get_bind().dialect.name == "postgresql":
                await session.execute(select(func.pg_advisory_xact_lock(_LOCK)))
            else:  # SQLite has one writer, and this makes us it before the first read
                await session.execute(update(AiUsageRow).where(false()).values(state="done"))
            self._refuse_over(feature, await self._spent(session, feature, owner), cost)
            row = AiUsageRow(
                id=uuid.uuid4().hex,
                owner_id=owner,
                feature=feature,
                model=self.model,
                state="reserved",
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_micros=cost,
                trace_id=trace_id(),
                created_at=self._clock(),
            )
            session.add(row)
            return row.id

    async def settle(
        self,
        ticket: str,
        input_tokens: int | None,
        output_tokens: int | None,
        *,
        failed: bool = False,
    ) -> None:
        """The real count. A count that the model didn't give stays as it was estimated. A call
        that failed cost nothing, or an outage would use up everybody's day."""
        if failed:
            input_tokens = output_tokens = 0
        async with self._sessions.begin() as session:
            row = await session.get(AiUsageRow, ticket)
            if row is None:
                return
            row.input_tokens = row.input_tokens if input_tokens is None else input_tokens
            row.output_tokens = row.output_tokens if output_tokens is None else output_tokens
            row.cost_micros = self.prices.micros(row.input_tokens, row.output_tokens)
            row.state = "failed" if failed else "done"

    async def spent(self, feature: Feature, owner: str) -> Spent:
        async with self._sessions() as session:
            return await self._spent(session, feature, owner)

    def _month(self) -> datetime:
        """When this month began in India, as the AI budget counts it."""
        return _midnight(self._clock().astimezone(IST).replace(day=1)).astimezone(UTC)

    async def _spent(self, session: Any, feature: Feature, owner: str) -> Spent:
        today, month = _midnight(self._clock().astimezone(UTC)), self._month()
        mine = (AiUsageRow.owner_id == owner) & (AiUsageRow.created_at >= today)
        cost = AiUsageRow.cost_micros
        row = (
            await session.execute(
                select(
                    func.coalesce(func.sum(case((mine, cost), else_=0)), 0),
                    func.coalesce(
                        func.sum(case((AiUsageRow.created_at >= month, cost), else_=0)), 0
                    ),
                ).where(AiUsageRow.feature == feature, AiUsageRow.created_at >= min(today, month))
            )
        ).one()
        return Spent(int(row[0]), int(row[1]))

    def _refuse_over(self, feature: Feature, spent: Spent, cost: int) -> None:
        caps, what = self.caps(feature), _WORDS[feature]
        if spent.mine_today + cost > caps.daily_usd_per_person * MICROS:
            words = f"Your spending limit for {what} today is used up. It resets at 00:00 UTC."
        elif spent.ours_this_month + cost > caps.monthly_usd * MICROS:
            words = f"This month's spending limit for {what} is used up."
        else:
            return
        log.info("ai_cap_reached", feature=feature)
        raise CapReached(words)

    # --- what the admin sees ---------------------------------------------------------------------

    async def lines(self, days: int) -> list[UsageLine]:
        """By day in UTC, person and feature, newest first."""
        since = _midnight(self._clock().astimezone(UTC)) - timedelta(days=days - 1)
        async with self._sessions() as session:
            day = _day(session.get_bind().dialect.name)
            failed = case((AiUsageRow.state == "failed", 1), else_=0)
            rows = await session.execute(
                select(
                    day,
                    AiUsageRow.owner_id,
                    AiUsageRow.feature,
                    func.count(),
                    func.sum(failed),
                    func.sum(AiUsageRow.input_tokens),
                    func.sum(AiUsageRow.output_tokens),
                    func.sum(AiUsageRow.cost_micros),
                )
                .where(AiUsageRow.created_at >= since)
                .group_by(day, AiUsageRow.owner_id, AiUsageRow.feature)
                .order_by(day.desc(), AiUsageRow.owner_id, AiUsageRow.feature)
            )
            return [
                UsageLine(
                    str(row[0]), row[1], _feature(row[2]), *(int(value or 0) for value in row[3:])
                )
                for row in rows
            ]

    async def month(self) -> dict[Feature, int]:
        async with self._sessions() as session:
            rows = await session.execute(
                select(AiUsageRow.feature, func.sum(AiUsageRow.cost_micros))
                .where(AiUsageRow.created_at >= self._month())
                .group_by(AiUsageRow.feature)
            )
            found = {row[0]: int(row[1]) for row in rows}
        return {feature: found.get(feature, 0) for feature in SWITCHES}

    async def names(self, owners: Sequence[str]) -> dict[str, str]:
        """The sign-in names behind the ids. Someone who was removed has none any more."""
        async with self._sessions() as session:
            rows = await session.execute(
                select(UserRow.id, UserRow.name).where(UserRow.id.in_(owners))
            )
            known = {IDEA_DESK: "Idea desk"} | {row.id: row.name for row in rows}
        return {o: known.get(o, "App owner" if o == OWNER else "Removed user") for o in owners}


def _day(dialect: str) -> ColumnElement[str]:
    if dialect == "postgresql":
        return func.to_char(func.timezone("UTC", AiUsageRow.created_at), text("'YYYY-MM-DD'"))
    return func.strftime(text("'%Y-%m-%d'"), AiUsageRow.created_at)


def _feature(name: str) -> Feature:
    return next(feature for feature in SWITCHES if feature == name)
