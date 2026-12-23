"""Makes a saved forecast again, from the saved model and the saved prices.

    python -m harness_prediction.rebuild <forecast-id> --dir <folder>

The folder is the one that ``harness-prediction demo`` or your own code saved to.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from .engine import Answers, ReproductionError, answer
from .inputs import InputError, InputStore
from .registry import FileModelRegistry, ModelRegistry, RegistryError
from .store import SqliteForecastStore
from .types import Forecast, NoForecast

# They tell when and in what state the first one was made, not what the model said.
_NOT_COMPARED = {"is_backfill", "model_status"}


def rebuild[F: Forecast | NoForecast](saved: F, registry: ModelRegistry, inputs: InputStore) -> F:
    """The same forecast, or the same reason for having none, worked out again.

    Raises ``ReproductionError`` when the result is not exactly the saved one.
    """
    data = inputs.load(saved.data_fingerprint)
    found: Answers = answer(
        data, saved.model_id, registry, as_of=saved.as_of_session, now=lambda: saved.created_at
    )
    everything: list[Forecast | NoForecast] = [*found.forecasts, *found.refused]
    again = next((f for f in everything if f.forecast_id == saved.forecast_id), None)
    if again is None:
        raise ReproductionError(f"the model now says nothing about {saved.instrument_id}")
    if not isinstance(again, type(saved)):
        raise ReproductionError("one time there is a forecast, and the other time there is none")
    before = saved.model_dump(exclude=_NOT_COMPARED)
    after = again.model_dump(exclude=_NOT_COMPARED)
    different = [name for name, value in before.items() if after[name] != value]
    if different:
        raise ReproductionError(f"made again, it has a different {', '.join(different)}")
    return again


def describe(again: Forecast | NoForecast) -> str:
    what = (
        f"chance of a gain {again.prob_positive!r}"
        if isinstance(again, Forecast)
        else f"no forecast: {again.reason}"
    )
    return (
        f"{again.forecast_id} is the same when made again.\n"
        f"{again.instrument_id}, {again.spec.horizon} sessions from {again.as_of_session}, "
        f"model {again.model_id}: {what}"
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Makes a saved forecast again and compares it.")
    parser.add_argument("forecast_id")
    parser.add_argument("--dir", type=Path, default=Path("var"), help="default: var")
    args = parser.parse_args(argv)
    path = args.dir / "forecasts.sqlite"
    if not path.is_file():
        parser.error(f"there are no forecasts in {args.dir}")
    with SqliteForecastStore(path) as store:
        saved = store.get(args.forecast_id)
    if saved is None:
        parser.error(f"no forecast has the id {args.forecast_id}")
    try:
        again = rebuild(
            saved, FileModelRegistry(args.dir / "models"), InputStore(args.dir / "inputs")
        )
    except (ReproductionError, RegistryError, InputError) as error:
        print(f"{args.forecast_id}: {error}")
        return 1
    print(describe(again))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
