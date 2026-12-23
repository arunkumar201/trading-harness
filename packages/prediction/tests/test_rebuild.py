"""A saved forecast can be made again, exactly, from what was saved with it."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from harness_prediction.data import MarketData
from harness_prediction.engine import Answers, ReproductionError, answer, train
from harness_prediction.evaluate import TrainSettings
from harness_prediction.inputs import InputError, InputStore
from harness_prediction.models import LightGbmSettings
from harness_prediction.rebuild import main, rebuild
from harness_prediction.registry import FileModelRegistry, ModelNotFoundError
from harness_prediction.sample import sample_market
from harness_prediction.store import SqliteForecastStore
from harness_prediction.types import Forecast, ForecastSpec, NoForecast

SPEC = ForecastSpec(horizon=5, target=0.03, loss=0.03)
FAST = TrainSettings(
    min_train_sessions=150,
    test_sessions=60,
    calibration_blocks=2,
    lightgbm=LightGbmSettings(trees=20, min_data_in_leaf=100, learning_rate=0.08),
    bootstrap_rounds=100,
)


@pytest.fixture(scope="module")
def saved(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Answers]:
    folder = tmp_path_factory.mktemp("saved")
    data = sample_market(stocks=30, sessions=330, signal=0.3)
    registry = FileModelRegistry(folder / "models")
    card = train(data, SPEC, FAST, registry, threads=2)
    session = data.sessions[-1]
    # One stock with no trade that day, so that one has a reason instead of a forecast.
    quiet = (data.bars["instrument_id"] == "NSE:SAMPLE001") & (data.bars["session"] == session)
    data = MarketData(
        bars=data.bars[~quiet],
        members=data.members,
        delistings=data.delistings,
        kind=data.kind,
        source=data.source,
        point_in_time_universe=data.point_in_time_universe,
    )
    found = answer(data, card.model_id, registry)
    InputStore(folder / "inputs").save(data.truncated(session.date()))
    with SqliteForecastStore(folder / "forecasts.sqlite") as store:
        store.save(found.forecasts)
    return folder, found


def test_every_forecast_is_the_same_when_made_again(saved: tuple[Path, Answers]) -> None:
    folder, found = saved
    registry, inputs = FileModelRegistry(folder / "models"), InputStore(folder / "inputs")
    for forecast in found.forecasts[:3]:
        # As it comes out of a store, where it was text.
        stored = Forecast.model_validate_json(forecast.model_dump_json())
        again = rebuild(stored, registry, inputs)
        assert again.prob_positive == forecast.prob_positive
        assert again == forecast
    (refused,) = (r for r in found.refused if r.instrument_id == "NSE:SAMPLE001")
    assert refused.reason.startswith("no trade on")
    stored_refusal = NoForecast.model_validate_json(refused.model_dump_json())
    assert rebuild(stored_refusal, registry, inputs) == refused


def test_a_different_number_is_named(saved: tuple[Path, Answers]) -> None:
    folder, found = saved
    changed = found.forecasts[0].model_copy(update={"prob_positive": 0.123})
    with pytest.raises(ReproductionError, match="a different prob_positive"):
        rebuild(changed, FileModelRegistry(folder / "models"), InputStore(folder / "inputs"))


def test_the_command(saved: tuple[Path, Answers], capsys: pytest.CaptureFixture[str]) -> None:
    folder, found = saved
    first = found.forecasts[0]
    assert main([first.forecast_id, "--dir", str(folder)]) == 0
    assert f"chance of a gain {first.prob_positive!r}" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["fc_unknown", "--dir", str(folder)])
    assert "no forecast has the id fc_unknown" in capsys.readouterr().err


def test_inputs_come_back_exactly_and_are_checked(tmp_path: Path) -> None:
    inputs = InputStore(tmp_path)
    made = sample_market(stocks=10, sessions=80)
    data = MarketData(
        bars=made.bars,
        members=made.members,
        delistings=made.delistings,
        kind=made.kind,
        source=made.source,
        point_in_time_universe=made.point_in_time_universe,
        suspended=frozenset({"NSE:SAMPLE001"}),
        calendar=pd.bdate_range(made.sessions[0], periods=90),
        real_moves=frozenset({("NSE:SAMPLE002", date(2021, 2, 1))}),
    )
    name = inputs.save(data)
    assert inputs.save(data) == name
    assert [path.name for path in tmp_path.iterdir()] == [f"{name}.npz"]
    again = inputs.load(name)
    for frame in ("bars", "members", "delistings"):
        pd.testing.assert_frame_equal(getattr(again, frame), getattr(data, frame), check_exact=True)
    assert (again.suspended, again.real_moves) == (data.suspended, data.real_moves)
    assert again.calendar is not None
    assert again.next_session(made.sessions[-1].date()) is not None

    other = inputs.save(sample_market(stocks=10, sessions=80, seed=2))
    (tmp_path / f"{other}.npz").replace(tmp_path / f"{name}.npz")
    with pytest.raises(InputError, match="changed after it was saved"):
        inputs.load(name)
    (tmp_path / f"{name}.npz").write_bytes(b"not a file of ours")
    with pytest.raises(InputError, match="can't be read"):
        inputs.load(name)
    np.savez(tmp_path / f"{name}.npz", facts=np.array([{"a": 1}], dtype=object))
    with pytest.raises(InputError, match="can't be read"):
        inputs.load(name)
    with pytest.raises(InputError, match="not saved here"):
        inputs.load("0" * 64)
    with pytest.raises(InputError, match="not the hash"):
        inputs.load("../secret")


def test_a_model_has_one_hash_for_everything(saved: tuple[Path, Answers], tmp_path: Path) -> None:
    folder, found = saved
    model_id = found.forecasts[0].model_id
    registry = FileModelRegistry(folder / "models")
    copy = FileModelRegistry(tmp_path)
    card, files = registry.load(model_id)
    copy.save(card, files)
    assert copy.digest(model_id) == registry.digest(model_id)
    other = FileModelRegistry(tmp_path / "other")
    other.save(card, {**files, "note.txt": b"more"})
    assert other.digest(model_id) != registry.digest(model_id)
    with pytest.raises(ModelNotFoundError):
        registry.digest("unknown")
