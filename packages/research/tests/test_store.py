"""The run store, through its public methods, on SQLite or on TEST_DATABASE_URL."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from harness_research.store import SqlRunStore, metadata
from harness_research.store_interface import QueueFull, RunStore
from harness_research.types import (
    Report,
    ReportClaim,
    RunRecord,
    RunRequest,
    RunStatus,
    Source,
    Usage,
)
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

pytestmark = pytest.mark.asyncio

NOON = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = NOON

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
async def engines(tmp_path: Path) -> AsyncIterator[tuple[AsyncEngine, AsyncEngine]]:
    """Two engines on one database, standing in for two processes."""
    url = os.environ.get("TEST_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
    first, second = create_async_engine(url), create_async_engine(url)
    async with first.begin() as connection:
        await connection.run_sync(metadata.drop_all)
    await SqlRunStore(first).create_tables()
    yield first, second
    await first.dispose()
    await second.dispose()


@pytest.fixture
def stores(engines: tuple[AsyncEngine, AsyncEngine], clock: Clock) -> list[RunStore]:
    return [SqlRunStore(engine, clock) for engine in engines]


@pytest.fixture
def store(stores: list[RunStore]) -> RunStore:
    return stores[0]


async def add(
    store: RunStore, symbol: str = "TCS", *, max_active: int = 100, max_per_day: int = 100
) -> RunRecord:
    record, created = await store.create(
        RunRequest(symbol=symbol), max_active=max_active, max_per_day=max_per_day
    )
    assert created
    return record


async def take(store: RunStore, owner: str = "w1", *, max_attempts: int = 3) -> RunRecord:
    record = await store.claim(owner, lease_seconds=30, max_attempts=max_attempts)
    assert record is not None
    return record


async def read(store: RunStore, run_id: str) -> RunRecord:
    record = await store.get(run_id)
    assert record is not None
    return record


def make_report(run_id: str, text: str = "Revenue grew 8%.") -> Report:
    return Report(
        run_id=run_id,
        symbol="TCS",
        question="Why did it fall?",
        created_at=NOON,
        model="fake",
        claims=[ReportClaim(text=text, sources=["s1"], agent="news", opinion=True)],
        sources=[Source(id="s1", title="Q3 \u20b9", text=text, provider="rss", fetched_at=NOON)],
        usage=Usage(model_calls=2, cost_usd=0.0123),
    )


# create, get, list


async def test_a_new_run_is_queued_and_can_be_read_back(store: RunStore) -> None:
    request = RunRequest(symbol="TCS", question="Why did it fall?")
    record, created = await store.create(request, max_active=5, max_per_day=5)
    assert created
    assert record.request == request
    assert (record.status, record.attempts, record.owner) == (RunStatus.QUEUED, 0, None)
    assert (record.state, record.report, record.cancel_requested) == ({}, None, False)
    assert record.created_at == record.updated_at == NOON
    assert await store.get(record.id) == record


async def test_an_unknown_run_is_none(store: RunStore) -> None:
    assert await store.get("nope") is None
    assert await store.cancel("nope") is None
    assert await store.claim("w1", lease_seconds=30) is None


async def test_recent_runs_come_newest_first(store: RunStore, clock: Clock) -> None:
    ids = []
    for symbol in ("A", "B", "C"):
        ids.append((await add(store, symbol)).id)
        clock.advance(seconds=1)
    assert [r.id for r in await store.list_recent()] == ids[::-1]
    assert [r.id for r in await store.list_recent(2)] == [ids[2], ids[1]]


async def test_the_same_request_returns_the_active_run_even_at_the_limit(store: RunStore) -> None:
    request = RunRequest(symbol="TCS", question="Why?")
    first, _ = await store.create(request, max_active=1, max_per_day=1)
    again, created = await store.create(request, max_active=1, max_per_day=1)
    assert (again.id, created) == (first.id, False)

    await take(store)
    again, created = await store.create(request, max_active=1, max_per_day=1)
    assert (again.id, again.status, created) == (first.id, RunStatus.RUNNING, False)


async def test_a_different_question_is_a_different_run(store: RunStore) -> None:
    await add(store)
    _, created = await store.create(
        RunRequest(symbol="TCS", question="Debt?"), max_active=9, max_per_day=9
    )
    assert created


async def test_each_person_reaches_only_their_own_runs(store: RunStore) -> None:
    request = RunRequest(symbol="TCS", question="Why?")
    limits = {"max_active": 9, "max_per_day": 9}
    first, _ = await store.create(request, requested_by="asha", **limits)
    second, created = await store.create(request, requested_by="ravi", **limits)
    assert created and second.id != first.id
    again, created = await store.create(request, requested_by="asha", **limits)
    assert (again.id, created) == (first.id, False)

    assert [r.id for r in await store.list_recent(requested_by="asha")] == [first.id]
    assert await store.get(first.id, requested_by="asha") == first
    assert await store.get(first.id, requested_by="ravi") is None
    assert await store.cancel(first.id, requested_by="ravi") is None
    assert await read(store, first.id) == first  # the worker sees it, and it still waits
    assert len(await store.list_recent()) == 2


async def test_a_finished_request_can_be_asked_again(store: RunStore) -> None:
    first = await add(store)
    await take(store)
    assert await store.finish(first.id, "w1", RunStatus.DONE)
    assert (await add(store)).id != first.id


async def test_queued_and_running_runs_count_towards_max_active(store: RunStore) -> None:
    first = await add(store, "A", max_active=2)
    await take(store)
    await add(store, "B", max_active=2)
    with pytest.raises(QueueFull):
        await add(store, "C", max_active=2)
    await store.finish(first.id, "w1", RunStatus.FAILED, error="boom")
    await add(store, "C", max_active=2)


async def test_the_daily_limit_counts_finished_runs_and_resets_at_midnight_utc(
    store: RunStore, clock: Clock
) -> None:
    clock.now = datetime(2026, 12, 22, 0, 0, tzinfo=UTC)
    await store.cancel((await add(store, "A", max_per_day=2)).id)
    clock.now = datetime(2026, 12, 22, 23, 59, 59, tzinfo=UTC)
    await add(store, "B", max_per_day=2)
    with pytest.raises(QueueFull):
        await add(store, "C", max_per_day=2)
    clock.advance(seconds=1)
    await add(store, "C", max_per_day=2)


async def test_two_processes_make_one_run_for_one_request(stores: list[RunStore]) -> None:
    request = RunRequest(symbol="TCS")
    results = await asyncio.gather(
        *(stores[i % 2].create(request, max_active=50, max_per_day=50) for i in range(20))
    )
    assert len({record.id for record, _ in results}) == 1
    assert sum(created for _, created in results) == 1


@pytest.mark.parametrize(("max_active", "max_per_day"), [(3, 50), (50, 3)])
async def test_two_processes_cannot_both_pass_a_limit(
    stores: list[RunStore], max_active: int, max_per_day: int
) -> None:
    results = await asyncio.gather(
        *(
            stores[i % 2].create(
                RunRequest(symbol=f"S{i}"), max_active=max_active, max_per_day=max_per_day
            )
            for i in range(20)
        ),
        return_exceptions=True,
    )
    assert sum(isinstance(result, tuple) for result in results) == 3
    assert sum(isinstance(result, QueueFull) for result in results) == 17
    assert len(await stores[0].list_recent(50)) == 3


# claim and leases


async def test_claim_takes_the_oldest_queued_run(store: RunStore, clock: Clock) -> None:
    first = await add(store, "A")
    clock.advance(seconds=1)
    second = await add(store, "B")
    taken = await take(store)
    assert (taken.id, taken.status, taken.owner, taken.attempts) == (
        first.id,
        RunStatus.RUNNING,
        "w1",
        1,
    )
    assert (await take(store, "w2")).id == second.id
    assert await store.claim("w3", lease_seconds=30) is None


async def test_many_claimers_never_share_a_run(stores: list[RunStore]) -> None:
    ids = {(await add(stores[0], f"S{i}")).id for i in range(10)}
    claimed = await asyncio.gather(
        *(stores[i % 2].claim(f"w{i}", lease_seconds=30) for i in range(30))
    )
    taken = [record for record in claimed if record is not None]
    assert len(taken) == 10
    assert {record.id for record in taken} == ids
    for record in taken:
        stored = await read(stores[0], record.id)
        assert (stored.owner, stored.attempts) == (record.owner, 1)


async def test_many_claimers_take_over_a_lapsed_run_once(
    stores: list[RunStore], clock: Clock
) -> None:
    await add(stores[0])
    await take(stores[0])
    clock.advance(seconds=31)
    claimed = await asyncio.gather(
        *(stores[i % 2].claim(f"n{i}", lease_seconds=30) for i in range(20))
    )
    assert [record.attempts for record in claimed if record is not None] == [2]


async def test_a_lapsed_lease_hands_the_run_and_its_checkpoint_on(
    store: RunStore, clock: Clock
) -> None:
    run = await add(store)
    await take(store)
    state = {"step": 3, "notes": ["a", {"b": None}]}
    assert await store.save_state(run.id, "w1", state)
    clock.advance(seconds=29)
    assert await store.claim("w2", lease_seconds=30) is None
    clock.advance(seconds=1)
    again = await take(store, "w2")
    assert (again.id, again.owner, again.attempts) == (run.id, "w2", 2)
    assert again.state == state


async def test_a_heartbeat_extends_the_lease(store: RunStore, clock: Clock) -> None:
    run = await add(store)
    await take(store)
    clock.advance(seconds=20)
    assert await store.heartbeat(run.id, "w1", lease_seconds=30) == "ok"
    clock.advance(seconds=20)
    assert await store.claim("w2", lease_seconds=30) is None


async def test_a_run_out_of_attempts_fails_and_the_next_one_is_taken(
    store: RunStore, clock: Clock
) -> None:
    bad = await add(store, "BAD")
    await take(store, max_attempts=2)
    clock.advance(seconds=31)
    await take(store, "w2", max_attempts=2)
    good = await add(store, "GOOD")
    clock.advance(seconds=31)
    assert (await take(store, "w3", max_attempts=2)).id == good.id
    failed = await read(store, bad.id)
    assert (failed.status, failed.attempts) == (RunStatus.FAILED, 2)
    assert failed.error is not None
    assert "2" in failed.error
    assert await store.heartbeat(bad.id, "w2", lease_seconds=30) == "lost"


async def test_a_lapsed_run_that_was_asked_to_cancel_is_cancelled(
    store: RunStore, clock: Clock
) -> None:
    run = await add(store)
    await take(store, max_attempts=1)
    await store.cancel(run.id)
    clock.advance(seconds=31)
    assert await store.claim("w2", lease_seconds=30, max_attempts=1) is None
    assert (await read(store, run.id)).status is RunStatus.CANCELLED


@pytest.mark.parametrize(("lease_seconds", "max_attempts"), [(0, 3), (30, 0)])
async def test_claim_refuses_senseless_numbers(
    store: RunStore, lease_seconds: float, max_attempts: int
) -> None:
    with pytest.raises(ValueError, match="must be"):
        await store.claim("w1", lease_seconds=lease_seconds, max_attempts=max_attempts)


# fencing


async def test_a_stale_worker_can_write_nothing(store: RunStore, clock: Clock) -> None:
    run = await add(store)
    await take(store, "old")
    clock.advance(seconds=31)
    await take(store, "new")
    before = await read(store, run.id)
    clock.advance(seconds=1)

    assert await store.heartbeat(run.id, "old", lease_seconds=999) == "lost"
    assert not await store.save_state(run.id, "old", {"stale": True})
    assert not await store.finish(run.id, "old", RunStatus.DONE, report=make_report(run.id))
    assert await read(store, run.id) == before

    clock.advance(seconds=29)  # the stale heartbeat didn't stretch the new worker's lease
    assert (await take(store, "third")).id == run.id


async def test_nobody_can_write_to_a_run_that_is_queued_or_over(store: RunStore) -> None:
    run = await add(store)
    assert await store.heartbeat(run.id, "w1", lease_seconds=30) == "lost"
    await take(store)
    assert await store.finish(run.id, "w1", RunStatus.FAILED, error="The model gave no answer.")
    before = await read(store, run.id)
    assert before.error == "The model gave no answer."

    assert await store.heartbeat(run.id, "w1", lease_seconds=30) == "lost"
    assert not await store.save_state(run.id, "w1", {"late": True})
    assert not await store.finish(run.id, "w1", RunStatus.DONE)
    assert await read(store, run.id) == before


# finish and cancel


async def test_a_report_comes_back_as_it_went_in(store: RunStore) -> None:
    run = await add(store)
    await take(store)
    report = make_report(run.id)
    assert await store.finish(run.id, "w1", RunStatus.DONE, report=report)
    done = await read(store, run.id)
    assert (done.status, done.report) == (RunStatus.DONE, report)
    assert await store.claim("w2", lease_seconds=30) is None


async def test_nul_characters_from_the_web_do_not_break_a_write(store: RunStore) -> None:
    run, _ = await store.create(
        RunRequest(symbol="TCS", question="a\0b"), max_active=9, max_per_day=9
    )
    assert run.request.question == "ab"
    await take(store)
    assert await store.save_state(run.id, "w1", {"k\0": ["x\0y"]})
    assert (await read(store, run.id)).state == {"k": ["xy"]}
    assert await store.finish(
        run.id, "w1", RunStatus.DONE, report=make_report(run.id, "x\0y"), error="e\0"
    )
    done = await read(store, run.id)
    assert (done.report, done.error) == (make_report(run.id, "xy"), "e")


@pytest.mark.parametrize("status", [RunStatus.QUEUED, RunStatus.RUNNING])
async def test_finish_only_takes_an_end_status(store: RunStore, status: RunStatus) -> None:
    run = await add(store)
    await take(store)
    with pytest.raises(ValueError, match="end status"):
        await store.finish(run.id, "w1", status)
    assert (await read(store, run.id)).status is RunStatus.RUNNING


async def test_cancelling_a_queued_run_ends_it(store: RunStore) -> None:
    run = await add(store)
    cancelled = await store.cancel(run.id)
    assert cancelled is not None
    assert cancelled.status is RunStatus.CANCELLED
    assert await store.claim("w1", lease_seconds=30) is None


async def test_cancelling_a_running_run_tells_its_worker(store: RunStore) -> None:
    run = await add(store)
    await take(store)
    asked = await store.cancel(run.id)
    assert asked is not None
    assert (asked.status, asked.cancel_requested) == (RunStatus.RUNNING, True)
    assert await store.heartbeat(run.id, "w1", lease_seconds=30) == "cancel"
    assert await store.finish(run.id, "w1", RunStatus.CANCELLED)
    assert (await read(store, run.id)).status is RunStatus.CANCELLED


async def test_a_run_that_finished_first_stays_done(store: RunStore) -> None:
    run = await add(store)
    await take(store)
    await store.cancel(run.id)
    assert await store.finish(run.id, "w1", RunStatus.DONE, report=make_report(run.id))
    done = await read(store, run.id)
    assert done.status is RunStatus.DONE
    assert await store.cancel(run.id) == done


async def test_a_cancel_racing_a_claim_is_never_lost(stores: list[RunStore]) -> None:
    async def race(claim: Callable[[], Awaitable[RunRecord | None]], run_id: str) -> None:
        await asyncio.gather(claim(), stores[1].cancel(run_id))

    for i in range(15):
        run = await add(stores[0], f"S{i}")
        await race(lambda: stores[0].claim("w1", lease_seconds=30), run.id)
        after = await read(stores[0], run.id)
        assert after.cancel_requested
        assert after.status in (RunStatus.CANCELLED, RunStatus.RUNNING)
