"""The job runner, on SQLite and on PostgreSQL.

uv run --all-packages pytest apps/api -k runner -m integration
"""

from __future__ import annotations

import asyncio
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from harness_api.worker.queue import JobQueue, JobStatus, NewJob
from harness_api.worker.runner import JobFunction, JobRunner, NotYet, Run, in_thread
from harness_api.worker.scheduler import Scheduler
from job_support import START, FakeClock, MakeQueue, ended, until

# A worker of its own, to kill. Its job writes each step to a file, and saves how far it is.
WORKER = """
import asyncio, os, sys
from pathlib import Path
from harness_api.db import create_engine, create_sessions
from harness_api.worker.queue import JobQueue
from harness_api.worker.runner import JobRunner

async def steps(run):
    for step in range(run.progress.get("done", 0), 10):
        with Path(sys.argv[2]).open("a") as out:
            out.write(f"{os.getpid()} {step}\\n")
        await run.save({"done": step + 1})
        await asyncio.sleep(0.1)

async def main():
    sessions = create_sessions(create_engine(sys.argv[1]))
    queue = JobQueue(sessions, lease_seconds=2)
    await JobRunner(queue, {"steps": steps}, poll_seconds=0.1).work(asyncio.Event())

asyncio.run(main())
"""


class Working:
    """A runner in the background of a test."""

    def __init__(self, queue: JobQueue, function: JobFunction, **options: object) -> None:
        self.stop = asyncio.Event()
        runner = JobRunner(queue, {"test": function}, poll_seconds=0.05, **options)  # type: ignore[arg-type]
        self.task = asyncio.create_task(runner.work(self.stop))

    async def __aenter__(self) -> Working:
        return self

    async def __aexit__(self, *_: object) -> None:
        self.stop.set()
        await self.task


async def test_a_key_is_queued_once(make_queue: MakeQueue) -> None:
    first, second = make_queue(), make_queue()
    job = NewJob("nse_daily:2026-12-21", "test", {"day": "2026-12-21"})
    added = await asyncio.gather(*(queue.add(job) for queue in (first, second) * 5))
    assert sorted(added) == [False] * 9 + [True]
    with pytest.raises(ValueError, match="64 characters"):
        await first.add(NewJob("x" * 65, "test"))


async def test_two_workers_never_run_one_key_together(
    make_queue: MakeQueue,
) -> None:
    running: set[str] = set()
    runs: list[str] = []

    async def job(run: Run) -> None:
        assert run.key not in running
        running.add(run.key)
        runs.append(run.key)
        await asyncio.sleep(0.05)
        running.remove(run.key)

    queue = make_queue()
    keys = [f"job:{n}" for n in range(30)]
    async with Working(queue, job), Working(make_queue(), job), Working(make_queue(), job):
        for key in keys:
            await queue.add(NewJob(key, "test"))
        for key in keys:
            assert (await ended(queue, key)).status is JobStatus.DONE
    assert sorted(runs) == sorted(keys)


async def test_a_killed_worker_leads_to_one_finished_job(
    jobs_url: str, make_queue: MakeQueue, tmp_path: Path
) -> None:
    queue, out = make_queue(), tmp_path / "steps.txt"
    await queue.add(NewJob("backfill:1", "steps"))

    def start() -> subprocess.Popen[bytes]:
        return subprocess.Popen([sys.executable, "-c", WORKER, jobs_url, str(out)])  # noqa: S603

    async def in_the_middle() -> bool:
        return out.exists() and len(out.read_text().splitlines()) >= 4

    first = start()
    others: list[subprocess.Popen[bytes]] = []
    try:
        await until(in_the_middle)
        os.kill(first.pid, signal.SIGKILL)
        first.wait()
        others = [start(), start()]
        job = await ended(queue, "backfill:1")
    finally:
        for process in (first, *others):
            process.kill()
            process.wait()
    assert (job.status, job.attempts, job.progress) == (JobStatus.DONE, 2, {"done": 10})
    lines = [line.split() for line in out.read_text().splitlines()]
    steps = [int(step) for _, step in lines]
    assert sorted(set(steps)) == list(range(10))
    assert len(steps) <= 11  # at most the step it died in is done twice
    assert len({pid for pid, _ in lines}) == 2  # one of the two others carried on


async def test_a_running_job_sees_a_cancel_within_two_seconds(
    make_queue: MakeQueue,
) -> None:
    queue = make_queue()
    started, seen = asyncio.Event(), asyncio.Event()

    async def job(run: Run) -> None:
        started.set()
        try:
            await asyncio.sleep(60)
        finally:
            seen.set()

    stop = asyncio.Event()
    # With the pauses of the real worker.
    worker = asyncio.create_task(JobRunner(queue, {"test": job}).work(stop))
    await queue.add(NewJob("long", "test"))
    await started.wait()
    asked = time.monotonic()
    await make_queue().cancel("long")
    await seen.wait()
    assert time.monotonic() - asked < 2
    assert (await ended(queue, "long")).status is JobStatus.CANCELLED
    stop.set()
    await worker


async def test_a_waiting_job_is_cancelled_at_once(make_queue: MakeQueue) -> None:
    queue = make_queue()
    await queue.add(NewJob("later", "test"))
    cancelled = await queue.cancel("later")
    assert cancelled is not None
    assert cancelled.status is JobStatus.CANCELLED
    assert await queue.claim(["test"]) is None
    assert await queue.cancel("unknown") is None


async def test_a_cancelled_job_waits_for_its_thread(make_queue: MakeQueue) -> None:
    queue = make_queue()
    started, wrote = asyncio.Event(), []
    loop = asyncio.get_running_loop()

    def slow() -> None:
        loop.call_soon_threadsafe(started.set)
        time.sleep(0.5)
        wrote.append(1)

    async def job(run: Run) -> None:
        await in_thread(slow)
        wrote.append(2)

    async with Working(queue, job):
        await queue.add(NewJob("thread", "test"))
        await started.wait()
        await queue.cancel("thread")
        assert (await ended(queue, "thread")).status is JobStatus.CANCELLED
        assert wrote == [1]


async def test_a_failed_job_is_tried_again_with_a_growing_wait(
    make_queue: MakeQueue,
) -> None:
    clock = FakeClock()
    queue = make_queue(clock=clock, max_attempts=4)
    tries: list[datetime] = []

    async def job(run: Run) -> None:
        tries.append(clock.now)
        raise RuntimeError("the file is broken\0")

    async with Working(queue, job, first_wait=timedelta(seconds=10)):
        await queue.add(NewJob("bad", "test"))
        for number, wait in enumerate((10, 20, 40), start=1):

            async def waiting(number: int = number) -> bool:
                found = await queue.get("bad")
                return (
                    found is not None
                    and found.attempts == number
                    and (found.status is JobStatus.QUEUED)
                )

            await until(waiting)
            again = await queue.get("bad")
            assert again is not None
            assert again.run_after - clock.now == timedelta(seconds=wait)
            clock.forward(seconds=wait)
        last = await ended(queue, "bad")
    assert (last.status, last.attempts) == (JobStatus.FAILED, 4)
    assert last.error == "RuntimeError: the file is broken"
    assert len(tries) == 4


async def test_not_yet_waits_without_using_up_a_try(make_queue: MakeQueue) -> None:
    clock = FakeClock()
    queue = make_queue(clock=clock, max_attempts=2)
    looks = 0

    async def job(run: Run) -> None:
        nonlocal looks
        looks += 1
        if looks < 6:
            raise NotYet("no file yet", timedelta(minutes=15))

    async def looked(times: int) -> bool:
        if looks != times:  # first, or a look could begin between the two
            return False
        found = await queue.get("daily")
        return found is not None and found.status is not JobStatus.RUNNING

    async with Working(queue, job):
        await queue.add(NewJob("daily", "test"))
        for times in range(1, 6):
            await until(lambda times=times: looked(times))
            found = await queue.get("daily")
            assert found is not None
            assert (found.attempts, found.error) == (0, "no file yet")
            clock.forward(minutes=15)
        done = await ended(queue, "daily")
    assert (done.status, done.error) == (JobStatus.DONE, None)


async def test_a_job_that_kills_its_worker_is_given_up(
    make_queue: MakeQueue,
) -> None:
    clock = FakeClock()
    queue = make_queue(clock=clock, max_attempts=2)
    await queue.add(NewJob("deadly", "test"))
    for _ in range(2):
        assert await queue.claim(["test"]) is not None
        assert await queue.claim(["test"]) is None  # someone has it
        clock.forward(seconds=31)
    assert await queue.claim(["test"]) is None
    found = await queue.get("deadly")
    assert found is not None
    assert found.status is JobStatus.FAILED
    assert "stopped 2 times" in str(found.error)


async def test_a_run_that_lost_its_job_writes_nothing(
    make_queue: MakeQueue,
) -> None:
    clock = FakeClock()
    queue = make_queue(clock=clock)
    await queue.add(NewJob("shared", "test"))
    old = await queue.claim(["test"])
    assert old is not None
    clock.forward(seconds=31)
    new = await queue.claim(["test"])
    assert new is not None
    assert await queue.beat(old) == "lost"
    assert not await queue.save_progress(old, {"done": 1})
    assert not await queue.end(old, JobStatus.DONE)
    assert not await queue.put_back(old, timedelta(), count=True)
    assert await queue.beat(new) == "ok"
    assert await queue.end(new, JobStatus.DONE)


async def test_a_worker_that_cannot_renew_ends_its_run_before_another_may_take_it(
    make_queue: MakeQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue, other = make_queue(lease_seconds=3), make_queue(lease_seconds=3)
    started, over = asyncio.Event(), asyncio.Event()

    async def job(run: Run) -> None:
        started.set()
        try:
            await asyncio.sleep(60)
        finally:
            over.set()

    async def away(_: object) -> None:
        raise ConnectionError("the database is away")

    monkeypatch.setattr(queue, "beat", away)
    async with Working(queue, job) as worker:
        await queue.add(NewJob("cut-off", "test"))
        await started.wait()
        worker.stop.set()  # it takes nothing new
        async with asyncio.timeout(3):
            await over.wait()
        assert await other.claim(["test"]) is None  # the lease still runs, so nobody else has it
    found = await other.get("cut-off")
    assert found is not None
    assert found.status is JobStatus.RUNNING  # its lease lapses by itself, and then it runs again


async def test_a_worker_that_stops_puts_its_job_back(
    make_queue: MakeQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("harness_api.worker.runner._STOP_SECONDS", 0.1)
    queue, started = make_queue(), asyncio.Event()

    async def job(run: Run) -> None:
        started.set()
        await run.save({"done": 3})
        await asyncio.sleep(60)

    async with Working(queue, job):
        await queue.add(NewJob("moved", "test"))
        await started.wait()
    found = await queue.get("moved")
    assert found is not None
    assert (found.status, found.attempts, found.progress) == (JobStatus.QUEUED, 0, {"done": 3})


async def test_a_worker_leaves_jobs_that_it_does_not_know(
    make_queue: MakeQueue,
) -> None:
    queue = make_queue()
    await queue.add(NewJob("new", "from_the_next_release"))
    assert await queue.claim(["test"]) is None
    assert await queue.claim([]) is None
    assert await queue.claim(["test", "from_the_next_release"]) is not None


async def test_the_scheduler_of_two_workers_queues_each_job_once(
    make_queue: MakeQueue,
) -> None:
    clock = FakeClock()

    def plan(now: datetime) -> list[NewJob]:
        """One job a day, for today and yesterday, so a missed day is caught up."""
        days = [now.date() - timedelta(days=back) for back in (1, 0)]
        return [NewJob(f"daily:{day}", "test", run_after=now + timedelta(hours=1)) for day in days]

    def broken(now: datetime) -> list[NewJob]:
        raise RuntimeError("no calendar")

    queue = make_queue(clock=clock)
    workers = [Scheduler(make_queue(clock=clock), [broken, plan], clock=clock) for _ in range(2)]
    assert sum(await asyncio.gather(*(worker.look() for worker in workers))) == 2
    clock.forward(days=1)
    assert sum([await worker.look() for worker in workers]) == 1
    waiting = await queue.get("daily:2026-12-22")
    assert waiting is not None
    assert waiting.run_after == START + timedelta(days=1, hours=1)
