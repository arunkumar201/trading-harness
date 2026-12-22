"""Response time budgets, with the app in this process and warm caches.

The limits are the agreed ones. LATENCY_FACTOR loosens them on slow shared machines.
"""

from __future__ import annotations

import os
import time
from collections.abc import Awaitable, Callable
from typing import Any

from api_support import Client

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
        "paper order": (
            await p95(lambda: client.post("/api/v1/paper/orders", json=order), runs=60),
            40,
        ),
    }
    print({name: round(ms, 2) for name, (ms, _) in measured.items()})
    late = {name: ms for name, (ms, budget) in measured.items() if ms > budget * FACTOR}
    assert not late
