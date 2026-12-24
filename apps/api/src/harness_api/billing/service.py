"""Which plan the caller's organisation has, what is used of it, and the refusal of the rest.

Without a billing provider there are no limits: that is one company on its own server. Its use is
counted all the same, so that the screen can show it.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import structlog
from harness.calendar import IST
from harness.paper import Clock, utc_now
from sqlalchemy import func, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import Audit
from harness_api.billing.plans import OFFERED, PLANS, TRIAL, UNLIMITED, Meter, Plan
from harness_api.billing.provider import BillingProvider
from harness_api.context import FIRST_ORGANISATION
from harness_api.db import Sessions, SubscriptionRow, UsageRow, UserRow, is_database_down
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
        """None when they aren't counted here. The file is still one for the whole server, so only
        the first organisation sees its number."""
        if self.active_alerts is None or current_organisation() != FIRST_ORGANISATION:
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

    async def _count(self, meter: Meter, month: date) -> bool:
        async def add(limit: int | None) -> bool:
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
                changed = update(UsageRow).where(*_is(meter, month)).values(used=UsageRow.used + 1)
                if limit is not None:
                    changed = changed.where(UsageRow.used < limit)
                return await session.scalar(changed.returning(UsageRow.used)) is not None

        if self._provider is None:
            try:
                return await add(None)
            except SQLAlchemyError as error:  # with no limits, counting must stop nobody
                if not is_database_down(error):
                    raise
                log.warning("usage_not_counted", meter=meter.value)
                return False
        async with self._sessions.begin() as session:
            subscription = await self._subscription(session)
        self._check_trial(subscription)
        limit = subscription.plan.limits[meter]
        if not await add(limit):
            raise self._full(meter, limit or 0)
        return True

    async def _give_back(self, meter: Meter, month: date) -> None:
        async with self._sessions.begin() as session:
            await session.execute(
                update(UsageRow)
                .where(*_is(meter, month), UsageRow.used > 0)
                .values(used=UsageRow.used - 1)
            )

    async def check_seats(self, session: AsyncSession) -> None:
        """After someone was let in, in the same transaction. Refuses it when that is one too many.

        The audit row that comes first keeps two of these from running at once.
        """
        if self._provider is None:
            return
        subscription = await self._subscription(session)
        self._check_trial(subscription)
        limit = subscription.plan.limits[Meter.SEATS]
        if limit is not None and await _seats(session) > limit:
            raise self._full(Meter.SEATS, limit)

    async def check_alerts(self) -> None:
        """Before one more alert is active."""
        if self._provider is None:
            return
        async with self._sessions.begin() as session:
            subscription = await self._subscription(session)
        self._check_trial(subscription)
        limit = subscription.plan.limits[Meter.ALERTS]
        if limit is not None and (await self._alerts() or 0) >= limit:
            raise self._full(Meter.ALERTS, limit)

    def _full(self, meter: Meter, limit: int) -> ApiError:
        what = _amount(meter, limit)
        if meter.monthly:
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
        if self._provider is None:
            return Subscription(UNLIMITED)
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
        return Subscription(PLANS[row.plan], row.trial_ends_at)

    async def change_plan(self, key: str) -> None:
        if self._provider is None:
            raise ApiError(409, "conflict", "This server has no plans to choose from.")
        plan = PLANS[key]
        if plan not in OFFERED or plan is TRIAL:
            raise ApiError(409, "conflict", f"{plan.name} can't be chosen.")
        async with self._sessions.begin() as session:
            now = (await self._subscription(session)).plan
            used = await self._used(session)
        if now is plan:
            raise ApiError(409, "conflict", f"You already have the {plan.name} plan.")
        over = [
            f"{_amount(meter, used[meter])} in use and room for {limit}"
            for meter, limit in plan.limits.items()
            # A month that is over its limit ends by itself.
            if not meter.monthly and limit is not None and (used[meter] or 0) > limit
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
                    "limit": subscription.plan.limits[meter],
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


def _amount(meter: Meter, count: int | None) -> str:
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
