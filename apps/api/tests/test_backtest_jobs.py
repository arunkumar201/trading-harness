"""Backtests in the background, from the API through the queue to a worker.

uv run --all-packages pytest apps/api -k backtest
"""

from __future__ import annotations

import asyncio
import multiprocessing
import os
import pickle
import signal
import struct
import subprocess
import sys
import threading
import time
from datetime import timedelta
from typing import Any

import pytest
import uvloop
from api_support import (
    BACKTESTS,
    Client,
    Connect,
    backtest_in,
    backtest_worker,
    make_hungry_provider,
    make_slow_provider,
)
from harness.research import BacktestSpec
from harness.tools.testing import assert_tool_contract
from harness_api.backtest_runs import KIND, job_key
from harness_api.context import Caller, Role, acting_as, caller
from harness_api.db import BacktestRow
from harness_api.store import BacktestStore
from harness_api.worker.jobs import backtest
from harness_api.worker.queue import JobQueue, JobStatus, NewJob
from job_support import MakeQueue, ended, until
from sqlalchemy import func, select

# A worker of its own, to kill, with a short lease so that the test doesn't wait 30 seconds.
WORKER = """
import asyncio, sys
sys.path.insert(0, sys.argv[2])
from api_support import make_slow_provider
from harness_api.db import create_engine, create_sessions
from harness_api.store import BacktestStore
from harness_api.worker.jobs.backtest import BacktestJob
from harness_api.worker.queue import JobQueue
from harness_api.worker.runner import JobRunner

async def main():
    sessions = create_sessions(create_engine(sys.argv[1]))
    job = BacktestJob(BacktestStore(sessions), make_slow_provider, seconds=60, memory_mb=2048)
    queue = JobQueue(sessions, lease_seconds=2)
    await JobRunner(queue, {"backtest": job}, poll_seconds=0.2).work(asyncio.Event())

if __name__ == "__main__":
    asyncio.run(main())
"""


async def start(client: Client, **body: Any) -> Any:
    reply = await client.post(BACKTESTS, json=body)
    assert reply.status_code in (200, 202), reply.text
    return reply.json()


async def test_a_run_goes_from_queued_to_done_and_is_not_done_twice(client: Client) -> None:
    run = await start(client)
    assert (run["state"], run["report"], run["error"]) == ("queued", None, None)
    assert run["progress"] == {"done": 0, "total": 614}
    listed = (await client.get(BACKTESTS)).json()
    assert listed["runs"] == []
    assert listed["jobs"] == [{k: v for k, v in run.items() if k != "report"}]
    assert (await start(client))["id"] == run["id"]  # still one run

    async with backtest_worker(client):
        done = await backtest_in(client, run["id"], "done")
        report = done["report"]
        assert (report["engine"], report["strategy_version"]) == ("paper", 1)
        assert len(report["equity"]) == 614 and report["warnings"]
        assert report["run_card"]["spec"]["strategy"]["id"] == "momentum"
        listed = (await client.get(BACKTESTS)).json()
        assert [r["id"] for r in listed["runs"]] == [run["id"]] and listed["jobs"] == []

        again = await client.post(BACKTESTS, json={"symbols": None, "strategy": "momentum"})
        assert again.status_code == 200 and again.json() == done
        forced = await client.post(BACKTESTS, json={"force": True})
        assert forced.status_code == 202 and forced.json()["id"] != run["id"]
        second = await backtest_in(client, forced.json()["id"], "done")
        assert second["report"]["run_card"]["result_hash"] == report["run_card"]["result_hash"]

        # A run saved before trades were listed still opens.
        assert report["trades"] and isinstance(report["closed_profit"], str)
        added = ("trades", "trades_left_out", "closed_profit")
        old = {k: v for k, v in report.items() if k not in added}
        async with client.services.sessions() as session:
            owner = await session.scalar(select(BacktestRow.owner_id).limit(1))
        await BacktestStore(client.services.sessions).save(old, "old", owner=owner)
        opened = await client.get(f"{BACKTESTS}/old")
        assert opened.status_code == 200, opened.text
        assert opened.json()["report"] == old  # as it was saved, without the three


async def test_new_prices_make_a_new_run(client: Client) -> None:
    pool = client.services.pool
    whole = await pool.plan(BacktestSpec())
    assert (await pool.plan(BacktestSpec())).fingerprint == whole.fingerprint
    earlier = await pool.plan(BacktestSpec.model_validate({"end": "2026-12-17"}))
    assert earlier.fingerprint != whole.fingerprint


async def test_a_running_backtest_shows_progress_and_stops_within_two_seconds(
    client: Client,
) -> None:
    async with backtest_worker(client, make_slow_provider):
        run = await start(client)
        await backtest_in(client, run["id"], "running")
        seen = []
        while len(set(seen)) < 3:
            now = (await client.get(f"{BACKTESTS}/{run['id']}")).json()
            assert now["state"] == "running" and now["progress"]["total"] == 614
            seen.append(now["progress"]["done"])
            await asyncio.sleep(0.05)
        assert seen == sorted(seen) and seen[-1] < 614

        asked = time.monotonic()
        reply = await client.post(f"{BACKTESTS}/{run['id']}/cancel")
        assert reply.status_code == 200 and reply.json()["cancel_requested"]
        stopped = await backtest_in(client, run["id"], "canceled")
        assert time.monotonic() - asked < 2
        assert stopped["report"] is None
        assert (await client.get(BACKTESTS)).json()["jobs"][0]["state"] == "canceled"
        # A second press changes nothing, and asking for the run again starts it again.
        assert (await client.post(f"{BACKTESTS}/{run['id']}/cancel")).status_code == 200
        again = await start(client)
        assert again["id"] == run["id"] and again["state"] in ("queued", "running")
        assert not again["cancel_requested"]
        await client.post(f"{BACKTESTS}/{run['id']}/cancel")
        await backtest_in(client, run["id"], "canceled")


async def test_a_waiting_backtest_is_cancelled_at_once(client: Client) -> None:
    run = await start(client)
    reply = await client.post(f"{BACKTESTS}/{run['id']}/cancel")
    assert reply.json()["state"] == "canceled"
    unknown = await client.post(f"{BACKTESTS}/none/cancel")
    assert unknown.status_code == 404


async def test_a_backtest_that_takes_too_long_fails_with_a_reason(client: Client) -> None:
    async with backtest_worker(client, make_slow_provider, seconds=1.5):
        run = await start(client)
        failed = await backtest_in(client, run["id"], "failed")
    assert failed["error"] == "The backtest took longer than 1.5 seconds."
    assert (await client.get(BACKTESTS)).json()["jobs"][0]["error"] == failed["error"]
    late = await client.post(f"{BACKTESTS}/{run['id']}/cancel")
    assert late.status_code == 409


async def test_a_backtest_that_needs_too_much_memory_fails(client: Client) -> None:
    async with backtest_worker(client, make_hungry_provider, memory_mb=600):
        run = await start(client)
        failed = await backtest_in(client, run["id"], "failed")
    assert failed["error"] == "The backtest needed more than 600 MB of memory."


async def test_a_backtest_whose_process_is_killed_is_tried_again(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    killed: list[int] = []
    next_message = backtest._next

    async def kill_the_first(incoming: Any) -> Any:
        message = await next_message(incoming)
        if not killed:
            pool = {worker._pid for worker in client.services.pool._workers}
            (child,) = {p.pid for p in multiprocessing.active_children()} - pool
            assert child is not None
            killed.append(child)
            os.kill(child, signal.SIGKILL)
        return message

    monkeypatch.setattr(backtest, "_next", kill_the_first)
    async with backtest_worker(client, first_wait=timedelta(seconds=0.1)):
        run = await start(client)
        await backtest_in(client, run["id"], "done")
    job = await JobQueue(client.services.sessions).get(job_key(run["id"]))
    assert job is not None and job.attempts == 2


def test_a_message_still_being_written_is_waited_for_on_uvloop_too() -> None:
    incoming, outgoing = multiprocessing.Pipe(duplex=False)
    body = pickle.dumps(("report", {}))
    # A Connection writes the length of a long report first, and then the report.
    os.write(outgoing.fileno(), struct.pack("!i", len(body)))
    rest = threading.Timer(0.2, os.write, (outgoing.fileno(), body))
    rest.start()
    try:
        read = backtest._next(incoming)
        assert asyncio.run(read, loop_factory=uvloop.new_event_loop) == ("report", {})
    finally:
        rest.join()
        incoming.close()
        outgoing.close()


async def test_only_so_many_backtests_wait(connect: Connect) -> None:
    async with connect(backtests_waiting=2) as client:
        first = await start(client, top_n=1)
        await start(client, top_n=2)
        full = await client.post(BACKTESTS, json={"top_n": 3})
        assert full.status_code == 429 and "2 backtests are waiting" in full.text
        assert (await start(client, top_n=1))["id"] == first["id"]  # the same run needs no room
        await client.post(f"{BACKTESTS}/{first['id']}/cancel")
        await start(client, top_n=3)


@pytest.mark.parametrize(
    ("body", "status", "text"),
    [
        ({"start": "2026-12-10"}, 400, "earlier start"),
        ({"strategy_version": 7}, 400, "no version 7 of momentum"),
        ({"strategy": "print(1)"}, 422, "strategy"),
        ({"code": "print(1)"}, 422, "code"),
    ],
)
async def test_a_run_that_cannot_work_is_refused_at_once(
    client: Client, body: dict[str, Any], status: int, text: str
) -> None:
    reply = await client.post(BACKTESTS, json=body)
    assert reply.status_code == status and text in reply.text
    assert (await client.get(BACKTESTS)).json()["jobs"] == []


async def test_a_killed_worker_leads_to_one_finished_run(
    jobs_url: str, make_queue: MakeQueue
) -> None:
    queue = make_queue()
    payload = {
        "spec": BacktestSpec().model_dump(mode="json"),
        "version": 1,
        "sessions": 614,
        "owner": caller().owner,
    }
    await queue.add(NewJob(job_key("one"), KIND, payload))
    here = os.path.dirname(__file__)

    def worker() -> subprocess.Popen[bytes]:
        return subprocess.Popen([sys.executable, "-c", WORKER, jobs_url, here])  # noqa: S603

    async def in_the_middle() -> bool:
        job = await queue.get(job_key("one"))
        return job is not None and job.progress.get("done", 0) > 20

    first = worker()
    others: list[subprocess.Popen[bytes]] = []
    try:
        await until(in_the_middle)
        first.kill()
        first.wait()
        others = [worker(), worker()]
        job = await ended(queue, job_key("one"))
    finally:
        for process in (first, *others):
            process.kill()
            process.wait()
    assert (job.status, job.attempts) == (JobStatus.DONE, 2)
    async with queue._sessions() as session:
        assert await session.scalar(select(func.count()).select_from(BacktestRow)) == 1
    # A worker that was only slow, and saves after another one did, changes nothing.
    store = BacktestStore(queue._sessions)
    saved = await store.get("one")
    assert saved is not None
    await store.save({**saved["report"], "warnings": ["late"]}, "one")
    assert await store.get("one") == saved


async def test_the_api_stays_quick_while_ten_wait_and_one_runs(connect: Connect) -> None:
    async with (
        connect(backtests_per_minute=100) as client,
        backtest_worker(client, make_slow_provider),
    ):
        runs = [await start(client, top_n=n) for n in range(1, 12)]
        await backtest_in(client, runs[0]["id"], "running")
        times = []
        for _ in range(200):
            await asyncio.sleep(0.005)
            asked = time.perf_counter()
            assert (await client.get("/healthz")).status_code == 200
            times.append((time.perf_counter() - asked) * 1000)
        states = [job["state"] for job in (await client.get(BACKTESTS)).json()["jobs"]]
        assert sorted(states) == ["queued"] * 10 + ["running"]
        print({"healthz ms, slowest": round(max(times), 1)})
        assert max(times) < 50 * float(os.environ.get("LATENCY_FACTOR", "1"))
        for run in runs:
            await client.post(f"{BACKTESTS}/{run['id']}/cancel")


async def test_the_chat_tools_keep_the_contract(client: Client) -> None:
    # The chat acts for whoever asked, who here is the person at this machine.
    with acting_as(Caller(kind="local", role=Role.ADMIN)):
        registry = client.services.registry
        starting = registry.get("start_backtest")
        started = await assert_tool_contract(starting, {"strategy": "momentum"})
        run_id = started.data["run_id"]
        assert started.data["state"] == "queued" and run_id in started.summary
        reading = registry.get("get_backtest")
        waiting = await assert_tool_contract(reading, {"run_id": run_id})
        assert "waiting for a worker" in waiting.summary
        async with backtest_worker(client):
            await backtest_in(client, run_id, "done")
        done = await assert_tool_contract(reading, {"run_id": run_id})
        assert "after costs" in done.summary and done.data["warnings"] and "equity" not in done.data
        assert (await assert_tool_contract(starting)).summary == done.summary
        missing = await client.post(
            "/api/v1/tools/get_backtest", json={"arguments": {"run_id": "nope"}}
        )
        assert missing.status_code == 400
        assert done.synthetic and waiting.synthetic
