"""Response time budgets, with the app in this process and warm caches.

The limits are the agreed ones. LATENCY_FACTOR loosens them on slow shared machines.
"""

from __future__ import annotations

import asyncio
import gc
import os
import time
from collections.abc import Awaitable, Callable
from typing import Any

from api_support import Client, Connect

FACTOR = float(os.environ.get("LATENCY_FACTOR", "1"))


async def p95(call: Callable[[], Awaitable[Any]], runs: int = 100) -> float:
    await call()
    times = []
    for _ in range(runs):
        started = time.perf_counter()
        reply = await call()
        times.append((time.perf_counter() - started) * 1000)
        assert reply.status_code == 200
    return sorted(times)[int(runs * 0.95) - 1]


async def test_budgets(client: Client) -> None:
    order = {"symbol": "ZELQORA", "side": "BUY", "quantity": 1}
    measured = {
        "healthz": (await p95(lambda: client.get("/healthz")), 5),
        "bars": (await p95(lambda: client.get("/api/v1/market/bars/ZELQORA")), 30),
        "overview": (await p95(lambda: client.get("/api/v1/market/overview")), 120),
        "screener": (await p95(lambda: client.get("/api/v1/market/screener")), 50),
        "paper order": (
            await p95(lambda: client.post("/api/v1/paper/orders", json=order), runs=60),
            40,
        ),
    }
    print({name: round(ms, 2) for name, (ms, _) in measured.items()})
    late = {name: ms for name, (ms, budget) in measured.items() if ms > budget * FACTOR}
    assert not late


async def test_backtests_do_not_slow_other_requests(connect: Connect) -> None:
    async with connect(backtests_per_minute=10_000) as client:
        await client.services.pool.warm_up()
        finished = 0

        async def keep_running() -> None:
            nonlocal finished
            while True:
                reply = await client.post("/api/v1/tools/run_backtest", json={"arguments": {}})
                assert reply.status_code == 200
                finished += 1

        async def spaced() -> Any:
            await asyncio.sleep(0.005)
            started = time.perf_counter()
            reply = await client.get("/healthz")
            times.append((time.perf_counter() - started) * 1000)
            return reply

        times: list[float] = []
        running = [asyncio.create_task(keep_running()) for _ in range(2)]
        for _ in range(200):
            assert (await spaced()).status_code == 200
        for task in running:
            task.cancel()
        await asyncio.gather(*running, return_exceptions=True)
        slow = sorted(times)[189]
        print({"healthz p95 with two backtests": round(slow, 2), "backtests": finished})
        assert finished >= 2
        assert slow < 10 * FACTOR


async def test_what_is_loaded_at_the_start_is_not_searched_for_garbage(connect: Connect) -> None:
    before = gc.get_freeze_count()
    async with connect():
        assert gc.get_freeze_count() > before
    assert gc.get_freeze_count() == 0  # or each app of a test run would stay in memory
