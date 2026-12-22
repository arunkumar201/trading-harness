"""Command line demo on sample data. Real data comes in through the Python interface."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from .engine import forecast, summary, train
from .evaluate import TrainSettings
from .registry import FileModelRegistry
from .sample import sample_market
from .store import SqliteForecastStore
from .tools import PredictionTools
from .types import ForecastSpec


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
        for spec in (
            ForecastSpec(horizon=5, target=0.03, loss=0.03),
            ForecastSpec(horizon=20, target=0.08, loss=0.06),
        ):
            card = train(data, spec, settings, registry)
            print(summary(card))
            print(f"  saved {store.save(forecast(data, card.model_id, registry))} new forecasts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
