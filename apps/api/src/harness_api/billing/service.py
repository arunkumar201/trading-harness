"""Which plan the caller's organisation has, what is used of it, and the refusal of the rest.

Without a billing provider there are no plans: that is one company on its own server. Its use is
counted all the same, so that the screen can show it. With or without plans, an operator may give an
organisation a limit of its own, which then counts in place of the plan's.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

import structlog
from harness.calendar import IST
from harness.paper import Clock, utc_now
from sqlalchemy import case, delete, func, insert, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import Audit
from harness_api.billing.plans import OFFERED, PLANS, TRIAL, UNLIMITED, USD, Meter, Plan
from harness_api.billing.provider import BillingProvider
from harness_api.db import (
    CustomerLimitRow,
    Sessions,
    SubscriptionRow,
    UsageRow,
    UserRow,
    is_database_down,
)
from harness_api.http import ApiError
from harness_api.tenancy import current_organisation

log = structlog.get_logger("harness_api.billing")

_WORDS = {
    Meter.SEATS: ("seat", "seats"),
    Meter.ALERTS: ("active alert", "active alerts"),
    Meter.ASSISTANT_MESSAGES: ("assistant message", "assistant messages"),
    Meter.RESEARCH_RUNS: ("research run", "research runs"),
    Meter.BACKTESTS: ("backtest", "backtests"),
}
_MAKE_ROOM = {
    Meter.SEATS: "Turn off or remove an account that nobody needs, or choose a larger plan.",
    Meter.ALERTS: "Pause or delete one, or ask an admin to choose a larger plan.",
}


@dataclass(slots=True)
class Use:
    """One use that was counted. ``counts`` set to False gives it back."""

    counts: bool = True


@dataclass(frozen=True, slots=True)
class Subscription:
    plan: Plan
    trial_ends_at: datetime | None = None
    own: Mapping[Meter, int | None] = field(default_factory=dict)
    """The limits that an operator set for this customer. They win over the plan's."""

    def limit(self, meter: Meter, plan: Plan | None = None) -> int | None:
        """The most of this meter, on this plan or on another. None: no limit."""
        return self.own[meter] if meter in self.own else (plan or self.plan).limits[meter]


class Billing:
    def __init__(
        self,
        sessions: Sessions,
        audit: Audit,
        provider: BillingProvider | None,
        clock: Clock = utc_now,
    ) -> None:
        self._sessions = sessions
        self._audit = audit
        self._provider = provider
        self._clock = clock
        # Set once the alerts are open. They have a file of their own.
        self.active_alerts: Callable[[], Awaitable[int]] | None = None

    async def _alerts(self) -> int | None:
        """Those of the caller's organisation. None in a process that has no alerts."""
        if self.active_alerts is None:
            return None
        return await self.active_alerts()

    # --- limits -------------------------------------------------------------------------------

    @asynccontextmanager
    async def use(self, meter: Meter) -> AsyncIterator[Use]:
        """Count one use of a monthly meter for the work inside, or refuse it.

        Work that fails to start is not counted.
        """
        month = self._month()
        counted = await self._count(meter, month)
        use = Use()
        try:
            yield use
        except BaseException:
            use.counts = False
            raise
        finally:
            if counted and not use.counts:
                await self._give_back(meter, month)

    async def _count(self, meter: Meter, month: date, amount: int = 1) -> bool:
        """False: it could not be counted, and that stops nobody here."""
        try:
            async with self._sessions.begin() as session:
                subscription = await self._subscription(session)
            self._check_trial(subscription)
            limit = subscription.limit(meter)
            counted = await self._add(meter, month, amount, limit)
        except SQLAlchemyError as error:
            # Without plans, counting must stop nobody.
            if self._provider is not None or not is_database_down(error):
                raise
            log.warning("usage_not_counted", meter=meter.value)
            return False
        if not counted:
            raise self._full(meter, limit or 0)
        return True

    async def _add(self, meter: Meter, month: date, amount: int, limit: int | None) -> bool:
        async with self._sessions.begin() as session:
            await _add_missing(
                session,
                UsageRow,
                {
                    "organisation_id": current_organisation(),
                    "meter": meter.value,
                    "month": month,
                    "used": 0,
                },
            )
            # One statement looks and counts, so that two at once can't share the last place.
            changed = update(UsageRow).where(*_is(meter, month)).values(used=UsageRow.used + amount)
            if limit is not None:
                changed = changed.where(UsageRow.used + amount <= limit)
            return await session.scalar(changed.returning(UsageRow.used)) is not None

    async def _give_back(self, meter: Meter, month: date, amount: int = 1) -> None:
        """A negative amount adds instead, also past the limit: it was used already."""
        left = UsageRow.used - amount
        async with self._sessions.begin() as session:
            await session.execute(
                update(UsageRow)
                .where(*_is(meter, month))
                .values(used=case((left < 0, 0), else_=left))
            )

    # --- what the AI model costs ----------------------------------------------------------------

    async def check_ai(self) -> None:
        """Before an answer starts: refuse it when nothing of this month's AI budget is left."""
        try:
            async with self._sessions.begin() as session:
                subscription = await self._subscription(session)
                limit = subscription.limit(Meter.AI_COST)
                used = 0
                if limit is not None:
                    row = await session.scalar(
                        select(UsageRow.used).where(*_is(Meter.AI_COST, self._month()))
                    )
                    used = row or 0
        except SQLAlchemyError as error:
            if self._provider is not None or not is_database_down(error):
                raise
            return
        if limit is not None and used >= limit:
            raise self._full(Meter.AI_COST, limit)

    async def hold_ai(self, amount: int) -> date | None:
        """Take the most that one call can cost, before it is made, or refuse the call.

        Calls made side by side can't pass the limit together. Returns the month it was taken from,
        for ``settle_ai``; None when it could not be counted.
        """
        month = self._month()
        return month if await self._count(Meter.AI_COST, month, amount) else None

    async def settle_ai(self, month: date, held: int, cost: int) -> None:
        """Put the real cost of the call in place of what was held for it."""
        if held != cost:
            await self._give_back(Meter.AI_COST, month, held - cost)

    async def check_seats(self, session: AsyncSession, more: int = 0) -> None:
        """After someone was let in, in the same transaction. Refuses it when that is one too many.

        ``more`` are people who don't have an account yet, such as one who is being invited.

        The audit row that comes first keeps two of these from running at once.
        """
        subscription = await self._subscription(session)
        self._check_trial(subscription)
        limit = subscription.limit(Meter.SEATS)
        if limit is not None and await _seats(session) + more > limit:
            raise self._full(Meter.SEATS, limit)

    async def check_alerts(self) -> None:
        """Before one more alert is active."""
        try:
            async with self._sessions.begin() as session:
                subscription = await self._subscription(session)
        except SQLAlchemyError as error:  # the alerts have a file of their own and work without it
            if self._provider is not None or not is_database_down(error):
                raise
            return
        self._check_trial(subscription)
        limit = subscription.limit(Meter.ALERTS)
        if limit is not None and (await self._alerts() or 0) >= limit:
            raise self._full(Meter.ALERTS, limit)

    def _full(self, meter: Meter, limit: int) -> ApiError:
        what = _amount(meter, limit)
        if meter is Meter.AI_COST:
            message = (
                f"This month's AI budget of {what} is used up. It starts again on "
                f"{_day(_next_month(self._month()))}. Until then the assistant takes commands such "
                "as /help. An admin can ask for more."
            )
        elif meter.monthly:
            message = (
                f"This month's {what} are used up. The count starts again on "
                f"{_day(_next_month(self._month()))}. An admin can choose a larger plan."
            )
        else:
            message = f"Your plan has room for {what}, and all are in use. {_MAKE_ROOM[meter]}"
        return ApiError(403, "plan_limit", message)

    def _check_trial(self, subscription: Subscription) -> None:
        ends = subscription.trial_ends_at
        if ends is not None and ends <= self._clock():
            raise ApiError(
                403,
                "plan_limit",
                f"The trial ended on {_day(ends.astimezone(IST).date())}. Nothing was deleted. An "
                "admin can choose a plan to go on.",
            )

    # --- the plan -----------------------------------------------------------------------------

    async def _subscription(self, session: AsyncSession) -> Subscription:
        """A customer without one starts the trial now."""
        rows = await session.scalars(
            select(CustomerLimitRow).where(
                CustomerLimitRow.organisation_id == current_organisation()
            )
        )
        own = {Meter(each.meter): each.most for each in rows}
        if self._provider is None:
            return Subscription(UNLIMITED, own=own)
        row = await session.get(SubscriptionRow, current_organisation())
        if row is None:
            now = self._clock()
            await _add_missing(
                session,
                SubscriptionRow,
                {
                    "organisation_id": current_organisation(),
                    "plan": TRIAL.key,
                    "started_at": now,
                    "trial_ends_at": now + timedelta(days=TRIAL.trial_days or 0),
                },
            )
            row = await session.get_one(SubscriptionRow, current_organisation())
        return Subscription(PLANS[row.plan], row.trial_ends_at, own)

    async def change_plan(self, key: str) -> None:
        if self._provider is None:
            raise ApiError(409, "conflict", "This server has no plans to choose from.")
        plan = PLANS[key]
        if plan not in OFFERED or plan is TRIAL:
            raise ApiError(409, "conflict", f"{plan.name} can't be chosen.")
        async with self._sessions.begin() as session:
            subscription = await self._subscription(session)
            used = await self._used(session)
        if subscription.plan is plan:
            raise ApiError(409, "conflict", f"You already have the {plan.name} plan.")
        over = [
            f"{_amount(meter, used[meter])} in use and room for {limit}"
            for meter in plan.limits
            # A month that is over its limit ends by itself.
            if not meter.monthly
            and (limit := subscription.limit(meter, plan)) is not None
            and (used[meter] or 0) > limit
        ]
        if over:
            raise ApiError(
                409,
                "conflict",
                f"{plan.name} is too small now: {', and '.join(over)}. Make room first.",
            )
        if await self._provider.change_plan(current_organisation(), plan):
            await self.put_in_force(plan)

    async def put_in_force(self, plan: Plan) -> None:
        async with self._sessions.begin() as session:
            before = (await self._subscription(session)).plan
            await self._audit.add(
                session,
                "plan.change",
                target=current_organisation(),
                before={"plan": before.key},
                after={"plan": plan.key},
            )
            await session.execute(
                update(SubscriptionRow)
                .where(SubscriptionRow.organisation_id == current_organisation())
                .values(plan=plan.key, started_at=self._clock(), trial_ends_at=None)
            )

    async def set_for_customer(
        self, plan: str | None = None, limits: Mapping[Meter, int | None] | None = None
    ) -> None:
        """By an operator, for the organisation that this runs as. What is over a new limit stays,
        and no more of it can be added.

        ``limits`` replaces every limit that was set before. One that isn't in it is the plan's.
        """
        if plan is not None and self._provider is None:
            raise ApiError(409, "conflict", "This server has no plans. Set limits instead.")
        now = self._clock()
        async with self._sessions.begin() as session:
            before = await self._subscription(session)
            own = before.own if limits is None else limits
            await self._audit.add(
                session,
                "plan.set",
                target=current_organisation(),
                before={"plan": before.plan.key, "limits": _named(before.own)},
                after={"plan": plan or before.plan.key, "limits": _named(own)},
            )
            if plan is not None:
                days = PLANS[plan].trial_days
                await session.execute(
                    update(SubscriptionRow)
                    .where(SubscriptionRow.organisation_id == current_organisation())
                    .values(
                        plan=plan,
                        started_at=now,
                        trial_ends_at=None if days is None else now + timedelta(days=days),
                    )
                )
            if limits is not None:
                await session.execute(
                    delete(CustomerLimitRow).where(
                        CustomerLimitRow.organisation_id == current_organisation()
                    )
                )
                for meter, most in limits.items():
                    await session.execute(
                        insert(CustomerLimitRow).values(
                            organisation_id=current_organisation(), meter=meter.value, most=most
                        )
                    )

    # --- the screen ---------------------------------------------------------------------------

    async def view(self) -> dict[str, Any]:
        async with self._sessions.begin() as session:
            subscription = await self._subscription(session)
            used = await self._used(session)
        month, ends = self._month(), subscription.trial_ends_at
        status = "active"
        if ends is not None:
            status = "trial_ended" if ends <= self._clock() else "trial"
        return {
            "plan": _shown(subscription.plan),
            "status": status,
            "trial_ends_at": ends,
            "month": month,
            "resets_on": _next_month(month),
            "usage": [
                {
                    "meter": meter,
                    "used": used[meter],
                    "limit": subscription.limit(meter),
                    "own_limit": meter in subscription.own,
                    "monthly": meter.monthly,
                }
                for meter in Meter
            ],
            "plans": [_shown(plan) for plan in OFFERED] if self._provider else [],
            "provider": {"name": self._provider.name, "sample": self._provider.sample}
            if self._provider
            else None,
        }

    async def _used(self, session: AsyncSession) -> dict[Meter, int | None]:
        rows = await session.execute(
            select(UsageRow.meter, UsageRow.used).where(
                UsageRow.organisation_id == current_organisation(), UsageRow.month == self._month()
            )
        )
        found = {str(meter): used for meter, used in rows.all()}
        return {
            Meter.SEATS: await _seats(session),
            Meter.ALERTS: await self._alerts(),
            **{meter: found.get(meter.value, 0) for meter in Meter if meter.monthly},
        }

    def _month(self) -> date:
        """The first day of this month in India."""
        return self._clock().astimezone(IST).date().replace(day=1)


async def _add_missing(session: AsyncSession, table: Any, values: dict[str, Any]) -> None:
    on_postgres = session.get_bind().dialect.name == "postgresql"
    add = postgresql.insert if on_postgres else sqlite.insert
    await session.execute(add(table).values(values).on_conflict_do_nothing())


async def _seats(session: AsyncSession) -> int:
    """Everyone with an account that is on. The login without a name takes no seat."""
    query = select(func.count()).select_from(UserRow).where(UserRow.disabled_at.is_(None))
    return await session.scalar(query) or 0


def _is(meter: Meter, month: date) -> tuple[Any, ...]:
    return (
        UsageRow.organisation_id == current_organisation(),
        UsageRow.meter == meter.value,
        UsageRow.month == month,
    )


def _next_month(month: date) -> date:
    return (month + timedelta(days=32)).replace(day=1)


def _day(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def _named(limits: Mapping[Meter, int | None]) -> dict[str, int | None]:
    return {meter.value: most for meter, most in limits.items()}


def _amount(meter: Meter, count: int | None) -> str:
    if meter is Meter.AI_COST:
        return f"${(count or 0) / USD:,.2f}"
    one, many = _WORDS[meter]
    return f"{count or 0:,} {one if count == 1 else many}"


def _shown(plan: Plan) -> dict[str, Any]:
    return {
        "key": plan.key,
        "name": plan.name,
        "about": plan.about,
        "limits": {meter.value: limit for meter, limit in plan.limits.items()},
        "price": plan.price,
        "trial_days": plan.trial_days,
    }
