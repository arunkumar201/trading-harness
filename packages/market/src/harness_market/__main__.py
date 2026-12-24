"""Try the service: ``python -m harness_market`` streams sample prices and prints its health.

``python -m harness_market --replay day.jsonl --out ./market-data`` replays a recorded day into
bar files.

``python -m harness_market --import-openquant ~/.openquant --out data/market`` copies the prices
that ``oq sync`` saved into the store that the app reads.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from datetime import timedelta
from pathlib import Path

from harness_market.feed import MarketFeed
from harness_market.openquant_files import import_openquant
from harness_market.providers import ReplaySource, SampleSource, practice_clock
from harness_market.store import BarStore


async def _run(args: argparse.Namespace) -> None:
    if args.replay:
        replay = ReplaySource(args.replay)
        store = BarStore(args.out, synthetic=replay.synthetic)
        feed = MarketFeed(replay, sorted({t.instrument for t in replay.ticks}), store=store)
        await feed.run(reconnect=False)
    else:
        clock = practice_clock()
        sample = SampleSource(ticks_per_second=args.rate, clock=clock)
        store = BarStore(args.out, synthetic=True)
        feed = MarketFeed(sample, sample.instruments(), store=store, clock=clock)
        day = sample.provider.last_session()
        feed.load_previous_closes(sample.daily(sample.instruments(), day - timedelta(days=10), day))
        running = asyncio.create_task(feed.run())
        await asyncio.sleep(args.seconds)
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)
    print(json.dumps(feed.health(), indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(prog="harness_market", description=__doc__)
    parser.add_argument("--replay", type=Path, help="recorded ticks, one JSON object per line")
    parser.add_argument("--import-openquant", type=Path, help="the folder oq sync wrote to")
    parser.add_argument("--out", type=Path, default=Path("market-data"))
    parser.add_argument("--seconds", type=float, default=10.0)
    parser.add_argument("--rate", type=float, default=100.0, help="sample ticks per second")
    logging.basicConfig(level=logging.INFO)
    args = parser.parse_args()
    if args.import_openquant:
        done = import_openquant(args.import_openquant, args.out)
        print(f"{done.bars} prices and {done.actions} splits and bonuses are new in {args.out}.")
        print(f"{done.left_out} rows had no usable price.")
        return
    asyncio.run(_run(args))


if __name__ == "__main__":
    main()
