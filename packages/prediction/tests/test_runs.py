"""Every training run is written down, can be repeated and is reported, the failed ones too."""

import json
import subprocess
import sys
from dataclasses import replace

import pytest

from harness_prediction import engine
from harness_prediction.cli import main
from harness_prediction.data import DataQualityError, NotEnoughHistory
from harness_prediction.engine import ReproductionError, source_fingerprint
from harness_prediction.evaluate import TrainSettings
from harness_prediction.models import LightGbmSettings
from harness_prediction.run_report import report
from harness_prediction.runs import load_runs, recorded_train, reproduce_run
from harness_prediction.sample import sample_market
from harness_prediction.types import DEFAULT_SPECS, DataKind, ReleaseCheck

H1, H5, H10, H20 = DEFAULT_SPECS
SMALL = TrainSettings(
    min_train_sessions=150,
    test_sessions=60,
    calibration_blocks=2,
    lightgbm=LightGbmSettings(trees=5, min_data_in_leaf=50),
    bootstrap_rounds=100,
)


@pytest.fixture(scope="module")
def made_up():
    return sample_market(stocks=20, sessions=300)


@pytest.fixture(scope="module")
def real(made_up):
    """The same prices, taken for real ones, so that the rules for real prices apply."""
    return replace(made_up, kind=DataKind.REAL, calendar=made_up.sessions)


def verdict(text, horizon):
    return next(line for line in text.splitlines() if line.startswith(f"| {horizon} |"))


def test_a_run_can_be_repeated_from_what_it_saved(tmp_path, made_up, monkeypatch):
    card = recorded_train(tmp_path, H5, SMALL, lambda: made_up, commit="abc123")
    (run,) = load_runs(tmp_path)
    assert (run.state, run.model_id, run.commit) == ("done", card.model_id, "abc123")
    assert run.data.fingerprint == made_up.fingerprint()
    assert run.settings == SMALL.model_dump(mode="json")
    assert run.code_version == source_fingerprint()
    assert run.checks == card.checks
    # Nothing but the folder is needed: the prices come from what the run saved.
    assert reproduce_run(tmp_path, run.run_id) == card
    changed = engine.build_report
    monkeypatch.setattr(engine, "build_report", lambda *a: changed(*a) | {"folds": 99})
    with pytest.raises(ReproductionError, match="folds"):
        reproduce_run(tmp_path, run.run_id)


def test_the_report_counts_failed_and_crashed_runs(tmp_path):
    def renamed():
        raise DataQualityError("NSE:OLD was renamed to NEW")

    def broken():
        raise ValueError("could not read 1234.55")

    with pytest.raises(DataQualityError):
        recorded_train(tmp_path, H1, SMALL, renamed)
    with pytest.raises(ValueError, match="could not read"):
        recorded_train(tmp_path, H5, SMALL, broken)
    crash = (
        "import os, sys\n"
        "from harness_prediction.runs import recorded_train\n"
        "from harness_prediction.evaluate import TrainSettings\n"
        "from harness_prediction.types import DEFAULT_SPECS\n"
        "recorded_train(sys.argv[1], DEFAULT_SPECS[2], TrainSettings(), lambda: os._exit(3))\n"
    )
    command = [sys.executable, "-c", crash, str(tmp_path)]
    done = subprocess.run(command, check=False)  # noqa: S603 - our own code
    assert done.returncode == 3

    text = report(tmp_path)
    assert "3 runs: 0 finished, 2 failed, 1 did not finish" in text
    assert "NSE:OLD was renamed to NEW" in text
    assert "ValueError" in text
    assert "1234.55" not in text  # a message of unknown origin can hold a price
    for spec in DEFAULT_SPECS:
        assert "FAIL" in verdict(text, spec.horizon)
    for run in load_runs(tmp_path):
        assert run.run_id in text
    with pytest.raises(ReproductionError, match="no figures"):
        reproduce_run(tmp_path, load_runs(tmp_path)[0].run_id)
    # A damaged record is still a run that was made.
    (tmp_path / "runs" / "damaged.json").write_text("{")
    assert "4 runs: 0 finished, 2 failed, 1 did not finish, 1 unreadable" in report(tmp_path)


def test_too_little_history_fails_the_horizon(tmp_path, real):
    card = recorded_train(tmp_path, H20, SMALL, lambda: real)
    assert card.report["test_sessions"] < 800
    with pytest.raises(NotEnoughHistory):
        recorded_train(tmp_path, H10, TrainSettings(), lambda: real)
    text = report(tmp_path)
    for horizon in (10, 20):
        assert "FAIL" in verdict(text, horizon)
        assert "not enough history" in verdict(text, horizon)


def test_a_real_run_says_that_renamed_stocks_are_not_joined(tmp_path, real):
    card = recorded_train(tmp_path, H5, SMALL, lambda: real)
    failed = {c.name for c in card.checks if not c.passed}
    assert {"renamed_stocks_joined", "settings_follow_the_rules"} <= failed
    assert "renamed stocks are not joined" in verdict(report(tmp_path), 5)


def test_the_newest_real_run_decides_and_earlier_ones_are_counted(
    tmp_path, made_up, real, monkeypatch
):
    def answers(passed):
        check = ReleaseCheck(name="ranks_stocks", passed=passed, detail="")
        monkeypatch.setattr(engine, "release_checks", lambda *a, **k: (check,))
        monkeypatch.setattr(engine, "real_run_checks", lambda *a: ())

    def refused():
        raise DataQualityError("bars is empty")

    answers(True)
    recorded_train(tmp_path, H5, SMALL, lambda: real)
    assert "| PASS |" in verdict(report(tmp_path), 5)
    # Neither made-up prices nor a run without figures decide anything.
    answers(False)
    recorded_train(tmp_path, H5, SMALL, lambda: made_up)
    with pytest.raises(DataQualityError):
        recorded_train(tmp_path, H5, SMALL, refused)
    assert "| PASS |" in verdict(report(tmp_path), 5)
    recorded_train(tmp_path, H5, SMALL, lambda: real)
    text = report(tmp_path)
    assert "| FAIL |" in verdict(text, 5)
    assert "1 of 2 real runs passed" in verdict(text, 5)
    assert "4 runs: 3 finished, 1 failed, 0 did not finish" in text


def test_a_damaged_record_leaves_no_horizon_passing(tmp_path, real, monkeypatch):
    """It may be a newer run that failed."""
    check = ReleaseCheck(name="ranks_stocks", passed=True, detail="")
    monkeypatch.setattr(engine, "release_checks", lambda *a, **k: (check,))
    monkeypatch.setattr(engine, "real_run_checks", lambda *a: ())
    recorded_train(tmp_path, H5, SMALL, lambda: real)
    assert "| PASS |" in verdict(report(tmp_path), 5)
    (tmp_path / "runs" / "damaged.json").write_text("{")
    assert "| FAIL |" in verdict(report(tmp_path), 5)
    assert "1 run record can't be read" in verdict(report(tmp_path), 5)


def test_an_edited_record_is_not_reproduced(tmp_path, made_up):
    recorded_train(tmp_path, H1, SMALL, lambda: made_up, years=15)
    (run,) = load_runs(tmp_path)
    assert run.years == 15
    assert "years 15" in report(tmp_path)
    path = tmp_path / "runs" / f"{run.run_id}.json"
    saved = path.read_text()
    edits = {
        "checks": lambda record: record["checks"][0].update(passed=True),
        "spec": lambda record: record["spec"].update(target=0.5),
        "settings": lambda record: record["settings"].update(seed=99),
        "data": lambda record: record["data"].update(stocks=999),
    }
    for part, change in edits.items():
        record = json.loads(saved)
        change(record)
        path.write_text(json.dumps(record))
        with pytest.raises(ReproductionError, match=f"record .* differs .*: {part}"):
            reproduce_run(tmp_path, run.run_id)


def test_the_commands_report_and_reproduce(tmp_path, made_up, capsys):
    recorded_train(tmp_path, H1, SMALL, lambda: made_up)
    (run,) = load_runs(tmp_path)
    assert main(["report", "--dir", str(tmp_path)]) == 0
    assert run.run_id in capsys.readouterr().out
    assert main(["reproduce", run.run_id, "--dir", str(tmp_path)]) == 0
    assert "same figures" in capsys.readouterr().out
    assert main(["reproduce", "nothing", "--dir", str(tmp_path)]) == 1
    assert "no run" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["report", "--dir", str(tmp_path / "not-there")])
