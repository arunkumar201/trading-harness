"""The larger feature set, on SAMPLE data. Nothing here says that it is good."""

import pandas as pd
import pytest

from harness_prediction import FileModelRegistry, ForecastSpec, ModelStatus, TrainSettings, train
from harness_prediction.challengers import CHECK, challenger_check, compare
from harness_prediction.engine import answer, reproduce
from harness_prediction.feature_sets import builder_of, fingerprint_of, specs_of
from harness_prediction.features import FEATURES, assert_no_lookahead, feature_fingerprint
from harness_prediction.models import LightGbmSettings
from harness_prediction.sample import sample_market

pytest.importorskip("vibe_factors")

SPEC = ForecastSpec(horizon=5, target=0.03, loss=0.03)
FAST = TrainSettings(
    min_train_sessions=150,
    test_sessions=60,
    calibration_blocks=2,
    lightgbm=LightGbmSettings(trees=5),
    bootstrap_rounds=100,
    features="core+alpha158",
)


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    data = sample_market(stocks=20, sessions=330)
    files = FileModelRegistry(tmp_path_factory.mktemp("models"))
    return data, files, train(data, SPEC, FAST, files, threads=2)


def test_the_larger_set_must_beat_the_core_set_on_the_same_periods(trained):
    _, _, card = trained
    assert len(card.feature_names) == len(specs_of("core+alpha158")) > 150 + len(FEATURES)
    found = card.report["challenge"]
    assert found["against"] == "core"
    (check,) = [c for c in card.checks if c.name == CHECK]
    assert check.passed is (found["net_gain"]["low"] is not None and found["net_gain"]["low"] > 0)
    assert card.status is ModelStatus.EXPERIMENTAL


def test_it_repeats_exactly_and_forecasts_with_its_own_features(trained):
    data, files, card = trained
    assert reproduce(data, card.model_id, files, threads=2) == card
    assert answer(data, card.model_id, files, threads=2).forecasts


def test_no_copied_feature_sees_the_future(trained):
    data, _, _ = trained
    assert_no_lookahead(data, build=builder_of("core+alpha158"), checkpoints=2)


def test_the_core_set_is_as_it_was():
    assert specs_of("core") == tuple(FEATURES.values())
    assert fingerprint_of("core") == feature_fingerprint() != fingerprint_of("core+alpha158")


def test_other_rows_are_never_compared():
    rows = pd.DataFrame({"instrument_id": ["a"], "session": [1], "fold": [0]})
    with pytest.raises(ValueError, match="same stocks"):
        compare(rows, rows.assign(fold=1), SPEC, FAST)


def test_too_few_sessions_never_pass():
    assert not challenger_check({"net_gain": {"mean": 1.0, "low": None, "high": None}}).passed
    assert not challenger_check({"net_gain": {"mean": 1.0, "low": -0.1, "high": 2.0}}).passed
    assert challenger_check({"net_gain": {"mean": 1.0, "low": 0.1, "high": 2.0}}).passed
