"""The daily check of the paper accounts against their trades."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from api_support import Client, Connect
from core_support import STOCK
from harness_api.account_checks import KIND, status_part
from harness_api.context import FIRST_ORGANISATION, Caller, acting_as
from harness_api.db import Base, JobRow, PaperAccountRow, Sessions, create_sessions
from harness_api.organisations import Organisations
from harness_api.worker.jobs import account_check, all_jobs
from harness_api.worker.queue import Job, JobQueue, JobStatus, NewJob
from harness_api.worker.runner import JobRunner
from job_support import FakeClock, ended
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine
from test_organisations import BETA, two
from test_recovery import holding

API = "/api/v1"
EVENING = datetime(2026, 12, 21, 11, tzinfo=UTC)  # Monday 16:30 IST
DAY = date(2026, 12, 21)


def queue_of(sessions: Sessions) -> JobQueue:
    clock = FakeClock()
    clock.now = EVENING
    return JobQueue(sessions, clock=clock)


async def check_all(client: Client, *organisations: str) -> list[Job]:
    """What the worker does after the close, with its own functions and plans."""
    queue = queue_of(client.services.sessions)
    functions, plans = all_jobs(client.services, queue)
    assert account_check.plan in plans
    return await run(queue, functions, *organisations)


async def run(queue: JobQueue, functions: Any, *organisations: str) -> list[Job]:
    for job in account_check.plan(EVENING):
        await queue.add(job)
    stop = asyncio.Event()
    ours = {kind: functions[kind] for kind in (account_check.ALL, KIND)}
    work = asyncio.create_task(JobRunner(queue, ours, poll_seconds=0.01).work(stop))
    try:
        await ended(queue, f"{account_check.ALL}:{DAY}")
        return [await ended(queue, f"{KIND}:{DAY}:{one}") for one in organisations]
    finally:
        stop.set()
        await work


async def buy(client: Client, stock: str = "ZELQORA") -> None:
    ticket = {"symbol": stock, "side": "BUY", "quantity": 3, "order_type": "MARKET"}
    reply = await client.post(f"{API}/paper/orders", json=ticket | {"client_order_id": stock})
    assert reply.is_success, reply.text


async def everything(engine: AsyncEngine) -> dict[str, list[Any]]:
    """Every row but those of the queue itself."""
    async with engine.connect() as connection:
        return {
            table.name: sorted(map(repr, await connection.execute(select(table))))
            for table in Base.metadata.sorted_tables
            if table.name != "jobs"
        }


async def shown(client: Client) -> dict[str, Any]:
    status = (await client.get(f"{API}/status")).json()
    (part,) = [part for part in status["parts"] if part["key"] == KIND]
    return part | {"overall": status["overall"]}


@pytest.mark.parametrize(
    ("now", "day"),
    [
        (datetime(2026, 12, 21, 9, 59, tzinfo=UTC), "2026-12-18"),  # before Monday's close
        (datetime(2026, 12, 21, 10, 1, tzinfo=UTC), "2026-12-21"),
        (datetime(2026, 12, 20, 12, tzinfo=UTC), "2026-12-18"),  # a Sunday
    ],
)
def test_the_plan_is_the_last_session_from_half_an_hour_after_its_close(
    now: datetime, day: str
) -> None:
    (job,) = account_check.plan(now)
    assert job.key == f"account_checks:{day}"
    assert job.run_after == datetime.fromisoformat(f"{day}T16:00+05:30")


async def test_right_books_give_a_stored_report_and_no_account_data_changes(
    connect: Connect,
) -> None:
    async with connect() as client:
        assert (await shown(client))["state"] == "off"
        await buy(client)
        assert (await client.next_session())["positions"]
        before = await everything(client.services.engine)
        (job,) = await check_all(client, FIRST_ORGANISATION)
        assert await everything(client.services.engine) == before
        assert job.status == JobStatus.DONE
        assert job.progress["ok"] is True and job.progress["account"] == "default-synthetic"
        assert job.progress["differences"] == []
        part = await status_part(client.services.sessions, EVENING)
        assert part.state == "ok"
        assert part.detail == "The check of 21 December found that the account fits its trades."
        # The next evening nobody made one, which must not look like a clean day.
        late = await status_part(client.services.sessions, EVENING + timedelta(days=1, hours=2))
        assert late.state == "limited" and "check of 22 December is missing" in late.detail


async def test_a_difference_fails_the_job_and_shows_on_the_status_page(connect: Connect) -> None:
    async with connect() as client:
        await buy(client)
        async with client.services.sessions.begin() as session:
            row = (await session.scalars(select(PaperAccountRow))).one()
            wrong = row.state | {"cash": "1.00"}
            await session.execute(update(PaperAccountRow).values(state=wrong))
        before = await everything(client.services.engine)
        (job,) = await check_all(client, FIRST_ORGANISATION)
        assert await everything(client.services.engine) == before  # found, not repaired
        assert (job.status, job.attempts) == (JobStatus.FAILED, 1)
        assert job.error == "The account doesn't fit its trades. Differences: 1."
        assert job.progress["ok"] is False and job.progress["difference_count"] == 1
        (found,) = job.progress["differences"]
        assert (found["store"], found["field"], found["stored"]) == ("account", "cash", "1")
        part = await shown(client)
        assert part["state"] == "down" and part["overall"] == "problems"
        assert "found 1 difference that" in part["detail"]
        assert "cash in account should be" in part["detail"]


async def test_a_check_that_cannot_be_made_is_not_shown_as_clean(connect: Connect) -> None:
    async with connect() as client:
        await buy(client)
        (job,) = await check_all(client, FIRST_ORGANISATION)
        async with client.services.sessions.begin() as session:
            await session.execute(
                update(JobRow).where(JobRow.id == job.key).values(status="failed", progress={})
            )
        part = await status_part(client.services.sessions, EVENING)
        assert part.state == "limited" and "could not be finished" in part.detail


async def test_each_organisation_gets_its_own_report(connect: Connect) -> None:
    async with two(connect) as (first, other):
        await buy(first)
        await buy(other, "NIMBRASK")
        with acting_as(Caller(organisation_id=BETA)):
            async with first.services.sessions.begin() as session:
                row = (await session.scalars(select(PaperAccountRow))).one()
                wrong = row.state | {"cash": "1.00"}
                await session.execute(update(PaperAccountRow).values(state=wrong))
        good, bad = await check_all(first, FIRST_ORGANISATION, BETA)
        assert (good.status, bad.status) == (JobStatus.DONE, JobStatus.FAILED)
        assert bad.progress["account"].startswith(f"org-{BETA}-")
        assert "cash" not in (bad.error or "")  # what an operator reads
        assert (await shown(other))["state"] == "down"
        assert "cash" not in (await shown(first))["detail"]


@pytest.mark.integration
async def test_the_rows_that_core_keeps_are_checked_and_left_alone(
    replayed: Any, engine: AsyncEngine
) -> None:
    await holding(replayed, engine)
    sessions = create_sessions(engine)
    queue = queue_of(sessions)
    checks = account_check.AccountChecks(queue, sessions, Organisations(sessions), "synthetic")
    before = await everything(engine)
    (good,) = await run(queue, checks.functions(), FIRST_ORGANISATION)
    assert (good.status, good.progress["fills"]) == (JobStatus.DONE, 1)
    assert await everything(engine) == before

    async with engine.begin() as connection:
        await connection.execute(text("UPDATE positions SET quantity = 12"))
    before = await everything(engine)
    assert await queue.run_again(NewJob(good.key, KIND, good.payload))
    (bad,) = await run(queue, checks.functions(), FIRST_ORGANISATION)
    assert bad.status == JobStatus.FAILED
    (found,) = bad.progress["differences"]
    assert found["field"] == f"{STOCK} quantity"
    assert (found["expected"], found["stored"]) == ("10", "12")
    assert await everything(engine) == before
