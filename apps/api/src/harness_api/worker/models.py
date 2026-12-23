"""Says which trained models the worker uses, and makes an old forecast again.

    python -m harness_api.worker.models list
    python -m harness_api.worker.models add <model-id> --by <your name>
    python -m harness_api.worker.models move <model-id> shadow --by <your name> --reason "..."
    python -m harness_api.worker.models rebuild <forecast-id>

``add`` takes a model from ``FORECAST_DIR/models``. A ``shadow`` model makes forecasts every evening
to be compared with the results. ``active`` is for a model that passed every check of its test
report. No tool of the chat can do any of this.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence

from harness.calendar import SessionCalendar
from harness_prediction import FileModelRegistry, ReproductionError
from harness_prediction.inputs import InputError, InputStore
from harness_prediction.rebuild import describe, rebuild
from harness_prediction.registry import RegistryError

from harness_api.audit import Audit
from harness_api.db import create_engine, create_sessions
from harness_api.forecasts import ForecastRecord, Models, RegistryRefusal, Stage
from harness_api.settings import Settings


async def run(settings: Settings, asked: argparse.Namespace) -> str:
    """Returns what to tell the person."""
    files = FileModelRegistry(settings.forecast_dir / "models")
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        sessions = create_sessions(engine)
        models = Models(sessions, Audit(settings.code_version))
        if asked.command == "list":
            lines = [
                f"{m.id}  {m.stage}  {'approved' if m.approved else 'experimental'}  "
                f"{'sample' if m.is_sample else 'real'} data  since {m.stage_at:%Y-%m-%d} "
                f"by {m.stage_by}: {m.stage_reason}"
                for m in await models.list()
            ]
            return "\n".join(lines) or "No model is registered."
        if asked.command == "add":
            card, digest = files.card(asked.model_id), files.digest(asked.model_id)
            new = await models.add(card, digest, asked.by)
            return f"{asked.model_id} is {'a candidate now' if new else 'there already'}."
        if asked.command == "move":
            stage = Stage(asked.stage)
            await models.move(asked.model_id, stage, person=asked.by, reason=asked.reason)
            return f"{asked.model_id} is {stage} now."
        saved = await ForecastRecord(sessions, SessionCalendar()).get(asked.forecast_id)
        if saved is None:
            raise RegistryRefusal(f"No forecast has the id {asked.forecast_id}.")
        return describe(rebuild(saved, files, InputStore(settings.forecast_dir / "inputs")))
    finally:
        await engine.dispose()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="The models that the worker uses.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    add = commands.add_parser("add")
    move = commands.add_parser("move")
    for command in (add, move):
        command.add_argument("model_id")
        command.add_argument("--by", required=True, help="your name")
    move.add_argument("stage", choices=[s.value for s in Stage if s is not Stage.CANDIDATE])
    move.add_argument("--reason", required=True)
    commands.add_parser("rebuild").add_argument("forecast_id")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    asked = _parser().parse_args(argv)
    try:
        print(asyncio.run(run(Settings(), asked)))
    except (RegistryRefusal, RegistryError, ReproductionError, InputError) as error:
        print(error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
