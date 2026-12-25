"""The evening check of the paper accounts: their books against their trades, and their fills."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pandas as pd
import pytest
from api_support import LAST_SESSION, PROVIDER, Client, Connect, DemoProvider, make_provider
from core_support import STOCK
from harness.market import MarketDataProvider
from harness_api.account_checks import KIND, status_part
from harness_api.audit import Audit
from harness_api.context import FIRST_ORGANISATION, Caller, acting_as
from harness_api.db import (
    AuditRow,
    Base,
    JobRow,
    PaperAccountRow,
    Sessions,
    create_sessions,
)
from harness_api.paper_run import CHECKED, main
from harness_api.trader_accounts import TraderAccounts
from harness_api.worker.jobs import all_jobs, paper_day
from harness_api.worker.queue import Job, JobQueue, JobStatus, NewJob
from harness_api.worker.runner import JobRunner, NotYet, Run
from job_support import FakeClock, ended
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine
from test_organisations import BETA, two
from test_recovery import holding
from trader_support import desk

API = "/api/v1"
EVENING = datetime(2026, 12, 21, 11, tzinfo=UTC)  # Monday 16:30 IST
DAY = date(2026, 12, 21)


def checks_of(
    sessions: Sessions,
    provider: MarketDataProvider = PROVIDER,
    now: datetime = EVENING,
) -> tuple[JobQueue, paper_day.PaperDays]:
    clock = FakeClock()
    clock.now = now
    queue = JobQueue(sessions, clock=clock)
    checks = paper_day.PaperDays(
        queue, sessions, TraderAccounts(sessions), Audit("test"), provider, clock=clock
    )
    return queue, checks


async def check_all(
    client: Client,
    *organisations: str,
    provider: MarketDataProvider = PROVIDER,
    now: datetime = EVENING,
) -> list[Job]:
    """What the worker does that evening."""
    queue, checks = checks_of(client.services.sessions, provider, now)
    return await run(queue, checks, *organisations, day=now.date())


async def run(
    queue: JobQueue, checks: paper_day.PaperDays, *organisations: str, day: date = DAY
) -> list[Job]:
    await queue.add(NewJob(f"{paper_day.ALL}:{day}", paper_day.ALL, {"day": day.isoformat()}))
    stop = asyncio.Event()
    work = asyncio.create_task(JobRunner(queue, checks.functions(), poll_seconds=0.01).work(stop))
    try:
        await ended(queue, f"{paper_day.ALL}:{day}")
        return [await ended(queue, f"{KIND}:{day}:{one}") for one in organisations]
    finally:
        stop.set()
        await work


async def buy(client: Client, stock: str = "ZELQORA") -> None:
    ticket = {"symbol": stock, "side": "BUY", "quantity": 3, "order_type": "MARKET"}
    order = ticket | {"client_order_id": f"{stock}-{datetime.now(UTC).timestamp()}"}
    reply = await client.post(f"{API}/paper/orders", json=order)
    assert reply.is_success, reply.text


async def everything(engine: AsyncEngine) -> dict[str, list[Any]]:
    """Every row but those of the queue and of the audit log, where the check is recorded."""
    async with engine.connect() as connection:
        return {
            table.name: sorted(map(repr, await connection.execute(select(table))))
            for table in Base.metadata.sorted_tables
            if table.name not in ("jobs", "audit_log", "audit_head")
        }


async def shown(client: Client) -> dict[str, Any]:
    status = (await client.get(f"{API}/status")).json()
    (part,) = [part for part in status["parts"] if part["key"] == "account_check"]
    return part | {"overall": status["overall"]}


async def recorded(sessions: Sessions) -> int:
    async with sessions() as session:
        query = select(func.count()).select_from(AuditRow).where(AuditRow.action == CHECKED)
        return int(await session.scalar(query) or 0)


@pytest.mark.parametrize(
    ("now", "day"),
    [
        (datetime(2026, 12, 21, 10, 29, tzinfo=UTC), None),  # Monday 15:59 IST, before its check
        (datetime(2026, 12, 21, 10, 30, tzinfo=UTC), "2026-12-21"),
        (datetime(2026, 12, 22, 3, 0, tzinfo=UTC), None),  # Tuesday morning: Monday is not made up
        (datetime(2026, 12, 20, 12, tzinfo=UTC), None),  # a Sunday
        (datetime(2026, 12, 25, 12, tzinfo=UTC), None),  # Christmas
    ],
)
def test_the_plan_is_only_todays_session_after_its_close(now: datetime, day: str | None) -> None:
    assert [job.key for job in paper_day.plan(now)] == ([f"paper_days:{day}"] if day else [])


async def test_the_worker_runs_it(connect: Connect) -> None:
    async with connect() as client:
        functions, plans = all_jobs(client.services, JobQueue(client.services.sessions))
        assert paper_day.plan in plans and {paper_day.ALL, KIND} <= functions.keys()


async def test_right_books_are_recorded_and_no_account_data_changes(connect: Connect) -> None:
    async with connect() as client:
        assert (await shown(client))["state"] == "off"
        await buy(client)
        assert (await client.next_session())["positions"]
        before = await everything(client.services.engine)
        (job,) = await check_all(client, FIRST_ORGANISATION)
        assert await everything(client.services.engine) == before
        assert job.status == JobStatus.DONE, job.error
        assert job.progress["ok"] is True and job.progress["account"] == "default-synthetic"
        assert (job.progress["fills"], job.progress["differences"]) == (1, [])
        assert await recorded(client.services.sessions) == 1
        part = await status_part(client.services.sessions, EVENING)
        assert part.state == "ok"
        assert part.detail == "The check of 21 December found that the account fits its trades."
        # The next evening nobody made one, which must not look like a clean day.
        late = await status_part(client.services.sessions, EVENING + timedelta(days=1, hours=4))
        assert late.state == "limited" and "check of 22 December is missing" in late.detail

        # A check looks only at the fills since the one before it.
        await buy(client, "NIMBRASK")
        await client.next_session()
        (next_day,) = await check_all(client, FIRST_ORGANISATION, now=EVENING + timedelta(days=1))
        assert (next_day.status, next_day.progress["fills"]) == (JobStatus.DONE, 1)


async def test_a_difference_fails_the_job_and_shows_on_the_status_page(connect: Connect) -> None:
    async with connect() as client:
        await buy(client)
        await client.next_session()
        async with client.services.sessions.begin() as session:
            row = (await session.scalars(select(PaperAccountRow))).one()
            wrong = row.state | {"cash": "1.00"}
            await session.execute(update(PaperAccountRow).values(state=wrong))
        before = await everything(client.services.engine)
        (job,) = await check_all(client, FIRST_ORGANISATION)
        assert await everything(client.services.engine) == before  # found, not repaired
        assert (job.status, job.attempts) == (JobStatus.FAILED, 1)
        assert job.error == "The account failed its evening check. Differences: 1."
        assert job.progress["ok"] is False and job.progress["difference_count"] == 1
        (found,) = job.progress["differences"]
        assert (found["store"], found["field"], found["stored"]) == ("account", "cash", "1")
        assert await recorded(client.services.sessions) == 1
        part = await shown(client)
        assert part["state"] == "down" and part["overall"] == "problems"
        assert "found 1 difference." in part["detail"]
        assert "cash in account should be" in part["detail"]


class Doubled(DemoProvider):
    """The exchange's file says twice the price that orders were filled at."""

    def _panel(self) -> dict[str, pd.DataFrame]:
        panel = super()._panel()
        return {name: frame if name == "volume" else frame * 2 for name, frame in panel.items()}


class Halved(DemoProvider):
    """Bars adjusted for a later split, at half the price as traded."""

    def bars(self, symbol: str, start: Any = None, end: Any = None) -> Any:
        found, meta = super().bars(symbol, start, end)
        prices = ("open", "high", "low", "close")
        return [
            bar.model_copy(update={name: getattr(bar, name) / 2 for name in prices})
            for bar in found
        ], meta


def moved_on(make: Callable[..., DemoProvider]) -> DemoProvider:
    provider = make(end=LAST_SESSION)
    provider.next_session()
    return provider


@pytest.mark.parametrize(("source", "status"), [(Doubled, "failed"), (Halved, "done")])
async def test_a_fill_must_lie_in_what_the_stock_traded_at(
    connect: Connect, source: type[DemoProvider], status: str
) -> None:
    async with connect() as client:
        await buy(client)
        await client.next_session()
        (job,) = await check_all(client, FIRST_ORGANISATION, provider=moved_on(source))
        assert job.status == status, job.progress
        if status == "failed":
            (found,) = job.progress["differences"]
            assert found["store"] == "fills"
            assert found["field"].startswith("ZELQORA price of fill ")
            assert found["expected"].startswith("from ")


async def waits(client: Client, provider: MarketDataProvider = PROVIDER) -> str:
    """Why Monday's check can't be made yet."""
    queue, checks = checks_of(client.services.sessions, provider)
    await queue.add(NewJob("one", KIND, {"day": DAY.isoformat()}))
    job = await queue.claim([KIND])
    assert job is not None
    with pytest.raises(NotYet) as not_yet:
        await checks.functions()[KIND](Run(job, queue))
    assert await recorded(client.services.sessions) == 0
    return str(not_yet.value)


@pytest.mark.parametrize("traded", [False, True])
async def test_it_waits_for_the_days_prices(connect: Connect, traded: bool) -> None:
    async with connect() as client:
        if traded:
            await buy(client)
            await client.next_session()
        assert "prices of 2026-12-21" in await waits(client, make_provider())  # ends on Friday


async def test_it_waits_for_the_account_to_reach_the_day(connect: Connect) -> None:
    async with connect() as client:
        await buy(client)
        PROVIDER.next_session()  # the prices are in, and nothing has used the account since
        assert "account has not reached 2026-12-21" in await waits(client)


async def test_a_second_run_of_a_day_finds_the_difference_again(connect: Connect) -> None:
    async with connect() as client:
        await buy(client)
        await client.next_session()
        queue, checks = checks_of(client.services.sessions, moved_on(Doubled))
        (first,) = await run(queue, checks, FIRST_ORGANISATION)
        assert await queue.run_again(
            NewJob(first.key, KIND, first.payload, organisation_id=FIRST_ORGANISATION)
        )
        (again,) = await run(queue, checks, FIRST_ORGANISATION)
        assert (first.status, again.status) == (JobStatus.FAILED, JobStatus.FAILED)
        assert again.progress["differences"] == first.progress["differences"] != []


async def test_a_missed_day_is_never_checked_later(connect: Connect) -> None:
    async with connect() as client:
        await buy(client)
        queue, checks = checks_of(client.services.sessions)  # it is Monday evening
        friday = LAST_SESSION.isoformat()
        await queue.add(NewJob("one", KIND, {"day": friday}))
        stop = asyncio.Event()
        work = asyncio.create_task(
            JobRunner(queue, checks.functions(), poll_seconds=0.01).work(stop)
        )
        job = await ended(queue, "one")
        stop.set()
        await work
        assert job.status == JobStatus.FAILED and "not checked on its evening" in str(job.error)
        assert await recorded(client.services.sessions) == 0


async def test_a_check_that_cannot_be_made_is_not_shown_as_clean(connect: Connect) -> None:
    async with connect() as client:
        await buy(client)
        await client.next_session()
        (job,) = await check_all(client, FIRST_ORGANISATION)
        async with client.services.sessions.begin() as session:
            await session.execute(
                update(JobRow).where(JobRow.id == job.key).values(status="failed", progress={})
            )
        part = await status_part(client.services.sessions, EVENING)
        assert part.state == "limited" and "could not be finished" in part.detail


async def test_report_and_explain(
    connect: Connect,
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DATABASE_URL", database_url)

    async def told(*arguments: str) -> tuple[int, str]:
        capsys.readouterr()  # what the app logged
        code = await main(arguments, now=EVENING)
        return code, capsys.readouterr().out

    async with connect() as client:
        assert await told("report") == (
            0,
            "No check has been made yet. Clean trading days in a row: 0 of 20\n",
        )
        await buy(client)
        await client.next_session()
        async with client.services.sessions.begin() as session:
            row = (await session.scalars(select(PaperAccountRow))).one()
            right = row.state
            await session.execute(update(PaperAccountRow).values(state=right | {"cash": "1.00"}))
        await check_all(client, FIRST_ORGANISATION)
        _, out = await told("report")
        assert "Clean trading days in a row: 0 of 20" in out
        assert "Last restart: 2026-12-21, unexplained differences: 1" in out

        assert (await told("explain", "2026-12-18", "typo"))[0] == 2  # nothing to explain
        assert (await told("explain", "2026-12-21", "I changed the cash by hand"))[0] == 0
        _, out = await told("report")
        assert "Clean trading days in a row: 1 of 20\nSince: 2026-12-21" in out
        assert "Last restart: none" in out and "rehearsal" in out
        assert "Fills checked in these days: 1" in out


async def test_each_organisation_has_its_own_record(connect: Connect) -> None:
    async with two(connect) as (first, other):
        await buy(first)
        await buy(other, "NIMBRASK")
        await first.next_session()
        await other.get(f"{API}/paper/account")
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
        assert await recorded(first.services.sessions) == 1
        with acting_as(Caller(organisation_id=BETA)):
            assert await recorded(first.services.sessions) == 1


async def test_each_traders_account_is_checked_and_only_they_hear_of_it(
    connect: Connect,
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    async with desk(connect) as company:
        await company.give_own_accounts()
        await buy(company["ravi"])
        await buy(company["mira"], "NIMBRASK")
        await buy(company["asha"])
        await company["ravi"].next_session()
        for name in ("mira", "asha", "vik"):
            await company[name].get(f"{API}/paper/account")
        async with company.client.services.sessions.begin() as session:
            row = await session.get_one(PaperAccountRow, await company.account_id("ravi"))
            wrong = row.state | {"cash": "1.00"}
            await session.execute(
                update(PaperAccountRow)
                .where(PaperAccountRow.id == row.id)
                .values(state=wrong)
                .execution_options(synchronize_session=False)
            )
        keys = [(await company.key(name)).own for name in ("ravi", "mira")]
        bad, good, shared = await check_all(company.client, *keys, FIRST_ORGANISATION)
        assert (bad.status, good.status) == (JobStatus.FAILED, JobStatus.DONE)
        assert bad.progress["account"] == await company.account_id("ravi")
        assert (good.progress["fills"], shared.progress["fills"]) == (1, 0)
        assert (await shown(company["ravi"]))["state"] == "down"
        for name in ("mira", "vik"):
            part = await shown(company[name])
            assert "found no difference" in part["detail"] and part["state"] != "down"

        # The paper run goes on with the shared account, whatever a trader's says.
        monkeypatch.setenv("DATABASE_URL", database_url)
        capsys.readouterr()
        assert await main(["report"], now=EVENING) == 0
        out = capsys.readouterr().out
        assert "Paper account: default-synthetic" in out and "in a row: 1 of 20" in out


@pytest.mark.integration
async def test_the_rows_that_core_keeps_are_checked_and_left_alone(
    replayed: Any, engine: AsyncEngine
) -> None:
    await holding(replayed, engine)
    sessions = create_sessions(engine)
    friday = EVENING - timedelta(days=3)  # the day that core's trades brought the account to
    queue, checks = checks_of(sessions, now=friday)
    before = await everything(engine)
    (good,) = await run(queue, checks, FIRST_ORGANISATION, day=friday.date())
    assert good.status == JobStatus.DONE, good.progress
    assert await everything(engine) == before

    async with engine.begin() as connection:
        await connection.execute(text("UPDATE positions SET quantity = 12"))
    before = await everything(engine)
    assert await queue.run_again(NewJob(good.key, KIND, good.payload))
    (bad,) = await run(queue, checks, FIRST_ORGANISATION, day=friday.date())
    assert bad.status == JobStatus.FAILED
    (found,) = bad.progress["differences"]
    assert found["field"] == f"{STOCK} quantity"
    assert (found["expected"], found["stored"]) == ("10", "12")
    assert await everything(engine) == before
