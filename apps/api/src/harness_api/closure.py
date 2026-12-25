"""Closing your own account: what is private to you goes, and what others rely on stays.

The activity log is not touched: an entry that vanished would break its chain. It gets one more
entry, that this account was closed. Paper orders stay too: the organisation keeps them, and cash
and holdings follow from them. A paper account of one's own is closed with the login, see
``trader_accounts``.
"""

from __future__ import annotations

from harness_research.store import events as research_steps
from harness_research.store import runs as research
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.auth.users import Users
from harness_api.backtest_runs import KIND
from harness_api.context import Caller
from harness_api.db import (
    BacktestRow,
    ChatAttachmentRow,
    ConversationRow,
    JobRow,
    OrderDraftRow,
    UserRow,
)
from harness_api.http import ApiError
from harness_api.vibe_factors.settings import KIND as FACTOR_TEST
from harness_api.worker.queue import JobStatus

_PRIVATE_JOBS = (KIND, FACTOR_TEST)
_WORKING = (JobStatus.QUEUED, JobStatus.RUNNING)


async def close_account(users: Users, who: Caller, typed_name: str) -> None:
    if not who.user_id:
        raise ApiError(
            409,
            "conflict",
            "You are not signed in with an account of your own, so there is none to close.",
        )
    if typed_name.strip().lower() != who.user:
        raise ApiError(422, "invalid_request", "Type your own name to close your account.")

    async def erase(session: AsyncSession, user: UserRow) -> None:
        if user.id != who.user_id:  # removed a moment ago, and the name given to someone else
            raise ApiError(409, "conflict", "This account was changed just now.")
        await _erase(session, user.id)

    await users.remove(who.user, action="account.close", first=erase)


async def _erase(session: AsyncSession, owner: str) -> None:
    """Everything that is private to this person. ``Users.remove`` deletes the login itself."""
    job_of = JobRow.payload["owner"].as_string() == owner
    working = await session.scalar(
        select(func.count())
        .select_from(JobRow)
        .where(JobRow.kind.in_(_PRIVATE_JOBS), job_of, JobRow.status.in_(_WORKING))
    )
    working = (working or 0) + (
        await session.scalar(
            select(func.count())
            .select_from(research)
            .where(research.c.requested_by == owner, research.c.status.in_(_WORKING))
        )
        or 0
    )
    if working:
        # A worker would save its result after the account is gone, where nobody could delete it.
        raise ApiError(
            409,
            "conflict",
            "A backtest, a factor test or a research run of yours is still at work. Stop it or "
            "wait for it, and then close your account.",
        )
    await session.execute(delete(ChatAttachmentRow).where(ChatAttachmentRow.owner_id == owner))
    await session.execute(delete(ConversationRow).where(ConversationRow.owner_id == owner))
    await session.execute(delete(BacktestRow).where(BacktestRow.owner_id == owner))
    await session.execute(delete(OrderDraftRow).where(OrderDraftRow.owner_id == owner))
    theirs = select(research.c.id).where(research.c.requested_by == owner)
    await session.execute(delete(research_steps).where(research_steps.c.run_id.in_(theirs)))
    await session.execute(delete(research).where(research.c.requested_by == owner))
    await session.execute(delete(JobRow).where(JobRow.kind.in_(_PRIVATE_JOBS), job_of))
