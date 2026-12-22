"""The load level in the architecture: 500 instruments, 2,000 ticks a second, 50 listeners.

This runs inside one process, so it leaves out the network and the socket writes.
"""

import asyncio
import time
from datetime import timedelta

from harness_market import InstrumentId, MarketFeed
from harness_market.providers import ReplaySource
from market_support import at, tick


async def test_ticks_reach_listeners_within_budget() -> None:
    names = [InstrumentId(f"NSE:S{n:03d}") for n in range(500)]
    feed = MarketFeed(ReplaySource([]), names)
    sent: dict[str, float] = {}
    delays: list[float] = []

    async def listen() -> None:
        sub = feed.hub.subscribe()
        while True:
            frame = await sub.get()
            now = time.perf_counter()
            delays.extend(now - sent[q["exchange_ts"]] for q in frame["quotes"][:1])

    listeners = [asyncio.create_task(listen()) for _ in range(50)]
    await asyncio.sleep(0)
    start = time.perf_counter()
    for batch in range(100):  # 20 ticks every 10 ms for one second
        await asyncio.sleep(max(0.0, start + batch / 100 - time.perf_counter()))
        for n in range(20):
            i = batch * 20 + n
            stamp = at("10:00:00") + timedelta(microseconds=i * 500)
            t = tick("10:00:00", 100, instrument=names[i % 500], seq=i)
            t = type(t)(t.instrument, t.price, t.quantity, stamp, stamp, t.source, i)
            sent[stamp.isoformat()] = time.perf_counter()
            feed.on_tick(t)
    await asyncio.sleep(0.05)
    for task in listeners:
        task.cancel()
    await asyncio.gather(*listeners, return_exceptions=True)
    assert feed.counts["accepted"] == 2000
    delays.sort()
    p99 = delays[int(len(delays) * 0.99)]
    print(f"\np99 tick to listener: {p99 * 1000:.1f} ms over {len(delays)} frames")
    assert p99 < 0.1  # the budget for tick to WebSocket
