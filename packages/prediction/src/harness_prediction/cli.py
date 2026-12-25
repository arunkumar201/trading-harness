"""Demo on sample data, and the report and repeat of saved training runs.

Real data comes in through the Python interface, or a training that an admin starts in the app.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from .engine import ReproductionError, answer, summary
from .evaluate import TrainSettings
from .inputs import InputError, InputStore
from .registry import FileModelRegistry, RegistryError
from .run_report import report
from .runs import recorded_train, reproduce_run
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
    listed = commands.add_parser("report", help="every training run, pass or fail, without prices")
    again = commands.add_parser("reproduce", help="repeat a saved run and compare the figures")
    again.add_argument("run_id")
    for command in (listed, again):
        command.add_argument("--dir", type=Path, required=True, help="where the runs are saved")
    args = parser.parse_args(argv)
    if args.command in ("report", "reproduce") and not args.dir.is_dir():
        parser.error(f"there is no folder {args.dir}")
    if args.command == "report":
        print(report(args.dir), end="")
        return 0
    if args.command == "reproduce":
        return _reproduce(args.dir, args.run_id)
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
            card = recorded_train(args.dir, spec, settings, lambda: data)
            print(summary(card))
            found = answer(data, card.model_id, registry)
            print(f"  saved {store.save(found.forecasts)} new forecasts")
            for refused in found.refused:
                print(f"  no forecast for {refused.instrument_id}: {refused.reason}")
    return 0


def _reproduce(folder: Path, run_id: str) -> int:
    try:
        card = reproduce_run(folder, run_id)
    # ValueError: a damaged record, or data that the rules refuse.
    except (ReproductionError, RegistryError, InputError, ValueError) as error:
        print(f"{run_id}: {error}")
        return 1
    failed = sum(not check.passed for check in card.checks)
    print(
        f"{run_id}: trained again from what it saved, it gives the same figures. "
        f"Model {card.model_id}, {failed} of {len(card.checks)} checks failed."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
