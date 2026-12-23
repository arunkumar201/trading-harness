"""Command line demo on sample data. Real data comes in through the Python interface."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from .engine import answer, summary, train
from .evaluate import TrainSettings
from .inputs import InputStore
from .registry import FileModelRegistry
from .sample import sample_market
from .store import SqliteForecastStore
from .tools import PredictionTools
from .types import DEFAULT_SPECS


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harness-prediction", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="train, forecast and rank on SAMPLE data")
    demo.add_argument("--dir", type=Path, required=True, help="where to save models and forecasts")
    demo.add_argument("--stocks", type=int, default=40)
    demo.add_argument("--sessions", type=int, default=450)
    demo.add_argument("--signal", type=float, default=0.05, help="strength of the planted pattern")
    call = commands.add_parser("call", help="call one read-only tool on saved results")
    call.add_argument("--dir", type=Path, required=True)
    call.add_argument("tool")
    call.add_argument("arguments", nargs="?", default="{}", help="JSON object")
    args = parser.parse_args(argv)
    args.dir.mkdir(parents=True, exist_ok=True)
    registry = FileModelRegistry(args.dir / "models")
    with SqliteForecastStore(args.dir / "forecasts.sqlite") as store:
        if args.command == "call":
            result = PredictionTools(store, registry).call(args.tool, json.loads(args.arguments))
            print(result.model_dump_json(indent=2))
            return 0 if result.ok else 1
        data = sample_market(stocks=args.stocks, sessions=args.sessions, signal=args.signal)
        settings = TrainSettings(min_train_sessions=200)
        # What a rebuild needs. See rebuild.py.
        InputStore(args.dir / "inputs").save(data.truncated(data.sessions[-1].date()))
        for spec in DEFAULT_SPECS:
            card = train(data, spec, settings, registry)
            print(summary(card))
            found = answer(data, card.model_id, registry)
            print(f"  saved {store.save(found.forecasts)} new forecasts")
            for refused in found.refused:
                print(f"  no forecast for {refused.instrument_id}: {refused.reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
