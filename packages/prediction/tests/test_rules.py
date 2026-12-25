"""The rules written in docs/models are the rules that the code applies."""

import re
import tomllib
from pathlib import Path
from typing import get_args

from harness_prediction import rules
from harness_prediction.engine import real_run_checks
from harness_prediction.evaluate import BASELINES, EQUAL_WEIGHT, TrainSettings
from harness_prediction.feature_sets import FeatureSet
from harness_prediction.types import DEFAULT_SPECS, ForecastSpec

TEXT = (Path(__file__).parents[3] / "docs" / "models" / "pass-rules.md").read_text()


def test_the_code_uses_the_written_numbers():
    written = tomllib.loads(TEXT.split("```toml\n")[1].split("```")[0])
    used = TrainSettings(most_stocks=rules.MOST_STOCKS)
    assert written == {
        "min_test_sessions": rules.MIN_TEST_SESSIONS,
        "min_blocks": rules.MIN_BLOCKS,
        "block_horizons": rules.BLOCK_HORIZONS,
        "confidence": rules.CONFIDENCE,
        "max_calibration_error": rules.MAX_CALIBRATION_ERROR,
        "renames_joined": rules.RENAMES_JOINED,
        "baselines": [*BASELINES, EQUAL_WEIGHT],
        "features": list(get_args(FeatureSet)),
        "horizons": [spec.model_dump() for spec in DEFAULT_SPECS],
        # TOML has no empty value, so a setting that is not set is not written.
        "settings": used.model_dump(mode="json", exclude={"features"}, exclude_none=True),
    }


def test_the_written_table_of_horizons_is_the_same():
    rows = re.findall(r"^\| (\d+) \| (\d+)% \| (\d+)% \| (\d+) \|$", TEXT, re.MULTILINE)
    assert [tuple(map(int, row)) for row in rows] == [
        (s.horizon, round(s.target * 100), round(s.loss * 100), rules.sessions_needed(s.horizon))
        for s in DEFAULT_SPECS
    ]


def failed(spec, settings):
    return {c.name: c.detail for c in real_run_checks(spec, settings) if not c.passed}


def test_only_the_written_settings_can_pass():
    official = TrainSettings(most_stocks=rules.MOST_STOCKS)
    assert "settings_follow_the_rules" not in failed(DEFAULT_SPECS[0], official)
    tuned = official.model_copy(update={"seed": 8, "bootstrap_rounds": 100})
    assert "bootstrap_rounds, seed" in failed(DEFAULT_SPECS[0], tuned)["settings_follow_the_rules"]
    other = ForecastSpec(horizon=5, target=0.01, loss=0.03)
    assert "target" in failed(other, official)["settings_follow_the_rules"]


def test_nothing_passes_while_renamed_stocks_are_not_joined():
    official = TrainSettings(most_stocks=rules.MOST_STOCKS)
    assert not rules.RENAMES_JOINED
    assert "renamed_stocks_joined" in failed(DEFAULT_SPECS[0], official)
