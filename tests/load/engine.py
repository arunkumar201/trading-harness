"""Times the technical analysis for many stocks, in one process and with nothing else running.

    uv run --all-packages python tests/load/engine.py                  5,000 stocks
    uv run --all-packages python tests/load/engine.py --stocks 500

It says how long the engine needs to start, to take in one price, to work out one reading, and to
scan every stock, and how much of a processor a given number of prices a second would take.
"""

from __future__ import annotations

import argparse
import asyncio
import gc
import random
import time
from collections.abc import Callable
from datetime import datetime, timedelta

from harness.domain import Instrument
from harness.market import SyntheticProvider
from harness_analysis import (
    AnalysisService,
    LiveAnalysisEngine,
    LiveQuote,
    Quality,
    ScanBoard,
    ScanQuery,
)
from harness_market.session import IST

TARGET_SCAN_MS = 250


class Stocks(SyntheticProvider):
    """The sample companies, and as many copies of them under other names as asked for."""

    def __init__(self, count: int) -> None:
        super().__init__()
        known = list(self._instruments)
        for n in range(count - len(known)):
            like = known[n % len(known)]
            name = f"LOAD{n:04d}"
            known.append(Instrument(symbol=name, name=f"{name} (demo)", sector=like.sector))
        self._instruments = known[:count]


def spread(times: list[float], scale: float = 1e6) -> str:
    ordered = sorted(times)
    p50, p99 = (ordered[int(len(ordered) * part)] * scale for part in (0.5, 0.99))
    return f"p50 {p50:8.1f}  p99 {p99:8.1f}"


def timed(work: Callable[[], object]) -> float:
    began = time.perf_counter()
    work()
    return time.perf_counter() - began


async def main(stocks: int, rate: int, quotes: int) -> None:
    provider = Stocks(stocks)
    day = provider.last_session() + timedelta(days=1)
    began = time.perf_counter()
    engine = LiveAnalysisEngine()
    service = AnalysisService(provider, engine)
    names = service.watch_all()
    print(f"Start-up, {len(names)} stocks: {time.perf_counter() - began:.1f} s")
    gc.freeze()  # as the app does once it has started

    rng = random.Random(7)  # noqa: S311 - made-up prices
    last = {name: engine.view(name).price for name in names}
    opened = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    first, others = [], []
    for n in range(quotes + len(names)):
        name = names[n] if n < len(names) else rng.choice(names)
        last[name] *= 1 + rng.uniform(-0.001, 0.001)
        at = opened + timedelta(seconds=n / rate)
        quote = LiveQuote(name, last[name], at, n + 1, n, Quality.SIMULATED)
        took = timed(lambda quote=quote: service.ingest(quote))  # type: ignore[misc]
        (first if n < len(names) else others).append(took)
    print(f"First price of a day for a stock, µs: {spread(first)}")
    print(f"Any other price, µs:                  {spread(others)}")
    busy = rate * sum(others) / len(others)
    print(f"{rate} prices a second would take {busy:.0%} of one processor")
    service.feed_running = True  # every stock is loaded
    scans, pages = [], []
    board = ScanBoard(service, max_age=0)
    began = time.perf_counter()
    await board.page(ScanQuery(limit=100))
    print(f"First scan of a day, ms:              {(time.perf_counter() - began) * 1000:.0f}")
    began = time.perf_counter()
    await asyncio.to_thread(engine.fill_patterns)
    print(f"Its patterns, in the background, s:   {time.perf_counter() - began:.1f}")
    views = [timed(lambda name=name: engine.view(name)) for name in names]  # type: ignore[misc]
    print(f"One reading, µs:                      {spread(views)}")
    for _ in range(10):
        began = time.perf_counter()
        await board.page(ScanQuery(limit=100))
        scans.append(time.perf_counter() - began)
    await board.close()
    kept = ScanBoard(service, max_age=3600)
    await kept.page(ScanQuery())
    for _ in range(100):
        began = time.perf_counter()
        await kept.page(ScanQuery(trend="up", sort="rsi", offset=100))
        pages.append(time.perf_counter() - began)
    worst = max(scans) * 1000
    print(f"Full scan, all readings made new, ms: {spread(scans, 1e3)}")
    print(f"A page of a scan made before, ms:     {spread(pages, 1e3)}")
    met = "met" if worst <= TARGET_SCAN_MS else "MISSED"
    print(f"Target for a full scan, {TARGET_SCAN_MS} ms: {met}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--stocks", type=int, default=5000)
    parser.add_argument("--rate", type=int, default=10_000, help="prices a second to judge by")
    parser.add_argument("--quotes", type=int, default=50_000)
    args = parser.parse_args()
    asyncio.run(main(args.stocks, args.rate, args.quotes))
