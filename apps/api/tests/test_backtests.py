from __future__ import annotations

import asyncio
import os
import signal
import threading
import time

import pytest
from api_support import Client, Connect, make_provider, send_half_a_result, until
from harness.research import BacktestSpec
from harness.tools import ToolError
from harness_api.backtests import BacktestPool


async def _start(pool: BacktestPool) -> int:
    await pool.warm_up()
    pid = pool._workers[0]._pid
    assert pid is not None
    return pid


async def test_it_runs_in_another_process(client: Client) -> None:
    ran_in = await client.services.pool._run(os.getpid)
    assert ran_in != os.getpid()


async def test_a_worker_that_dies_is_replaced_and_the_run_tried_again() -> None:
    pool = BacktestPool(make_provider, workers=1, timeout=60)
    first = await _start(pool)
    os.kill(first, signal.SIGKILL)
    report = await pool.backtest(BacktestSpec())
    assert report.metrics.final_net_value
    assert pool._workers[0]._pid != first
    await pool.close()


async def test_a_run_that_takes_too_long_is_stopped() -> None:
    pool = BacktestPool(make_provider, workers=1, timeout=0.3)
    pid = await _start(pool)
    with pytest.raises(ToolError, match=r"longer than 0\.3 seconds"):
        await pool._run(time.sleep, 30)

    async def gone() -> bool:
        return not _alive(pid)

    await until(gone)
    pool._timeout = 60
    assert await pool._run(os.getpid) != pid
    await pool.close()


async def test_a_worker_stopped_while_it_sends_a_result_does_not_hang_the_app() -> None:
    pool = BacktestPool(make_provider, workers=1, timeout=1)
    await _start(pool)
    worker = pool._workers[0]
    executor = worker._pool
    assert executor is not None
    writer = executor._result_queue._writer
    run = asyncio.create_task(pool._run(send_half_a_result))
    await asyncio.sleep(0.5)
    stopping = threading.Thread(target=worker.stop, kwargs={"wait": True})
    stopping.start()
    try:
        await asyncio.to_thread(stopping.join, 10)
        assert not stopping.is_alive()
    finally:
        writer.close()  # so that a failure doesn't hang the test run too
        await asyncio.gather(run, return_exceptions=True)
        await pool.close()


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


async def test_a_long_queue_is_refused(connect: Connect) -> None:
    async with connect(backtest_workers=1) as client:
        pool = client.services.pool
        waiting = [asyncio.create_task(pool._run(time.sleep, 0.05)) for _ in range(9)]
        await asyncio.sleep(0)
        with pytest.raises(ToolError, match="Too many backtests"):
            await pool.backtest(BacktestSpec())
        await asyncio.gather(*waiting)


async def test_a_bad_stock_is_explained(client: Client) -> None:
    reply = await client.post("/api/v1/research/backtests", json={"symbols": ["NOSUCH"]})
    assert reply.status_code == 400 and "NOSUCH" in reply.json()["error"]["message"]
