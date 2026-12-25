from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from harness_prediction.tracking import (
    MlflowTracker,
    NullTracker,
    RunTracker,
    TrackingError,
    flatten_metrics,
)
from harness_prediction.types import DataKind, ForecastSpec, ModelCard, ModelStatus

CARD = ModelCard(
    model_id="h5-abc123",
    created_at=datetime(2026, 1, 5, tzinfo=UTC),
    spec=ForecastSpec(horizon=5, target=0.03, loss=0.03),
    status=ModelStatus.EXPERIMENTAL,
    data_kind=DataKind.SAMPLE,
    data_source="sample",
    data_fingerprint="d1",
    train_start=date(2020, 1, 1),
    train_end=date(2025, 12, 1),
    label_end=date(2025, 12, 8),
    instruments=200,
    rows=100_000,
    feature_names=("ret_5",),
    feature_fingerprint="f1",
    settings={"lightgbm": {"trees": 200}, **{f"extra{n}": n for n in range(150)}},
    library_versions={"lightgbm": "4.5"},
    code_version="c1",
    checks=(),
    report={"rank_ic": 0.03, "folds": [{"brier": 0.2}, {"brier": 0.3}], "beats(5%)": 1},
)


def test_null_tracker_is_a_tracker() -> None:
    tracker: RunTracker = NullTracker()
    tracker.log(CARD, {"a": b""})


def test_flatten_keeps_only_finite_numbers() -> None:
    report = {
        "a": {"b": 1, "text": "x", "flag": True, "none": None},
        "folds": [{"ic": 0.5}, {"ic": float("nan")}],
        "series": list(range(51)),
    }
    assert flatten_metrics(report) == {"a.b": 1.0, "folds.0.ic": 0.5}


def test_missing_mlflow_gives_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "mlflow", None)
    with pytest.raises(TrackingError, match="MLflow is not installed"):
        MlflowTracker("sqlite:///x.db", "e")


@pytest.fixture
def tracker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MlflowTracker:
    pytest.importorskip("mlflow")
    # The database backend is not part of mlflow-skinny.
    if importlib.util.find_spec("sqlalchemy") and importlib.util.find_spec("alembic"):
        uri = f"sqlite:///{tmp_path / 'mlflow.db'}"
    else:
        monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")
        uri = (tmp_path / "runs").as_uri()
    return MlflowTracker(uri, "forecasts", artifact_location=(tmp_path / "artifacts").as_uri())


def test_mlflow_run_holds_everything(tracker: MlflowTracker, tmp_path: Path) -> None:
    mlflow: Any = pytest.importorskip("mlflow")
    tracker.log(CARD, {"weights.txt": b"tree"})
    tracker.log(CARD, {})

    client = mlflow.MlflowClient(tracking_uri=tracker._tracking_uri)
    experiment = client.get_experiment_by_name("forecasts")
    runs = client.search_runs([experiment.experiment_id])
    assert len(runs) == 2
    run = min(runs, key=lambda r: r.info.start_time)
    assert run.info.status == "FINISHED"
    assert run.data.metrics == {
        "rank_ic": 0.03,
        "folds.0.brier": 0.2,
        "folds.1.brier": 0.3,
        "beats_5__": 1.0,
    }
    assert run.data.params["settings.lightgbm.trees"] == "200"
    assert run.data.params["settings.extra149"] == "149"
    expected_tags = {
        "model_id": "h5-abc123",
        "data_kind": "sample",
        "status": "experimental",
        "data_fingerprint": "d1",
        "feature_fingerprint": "f1",
    }
    assert expected_tags.items() <= run.data.tags.items()
    saved = {path.name: path for path in (tmp_path / "artifacts").rglob("*") if path.is_file()}
    assert saved["weights.txt"].read_bytes() == b"tree"
    assert ModelCard.model_validate_json(saved["card.json"].read_bytes()) == CARD


def test_failure_is_a_tracking_error_and_marks_the_run(
    tracker: MlflowTracker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mlflow: Any = pytest.importorskip("mlflow")

    def fail(*_: object, **__: object) -> None:
        raise ConnectionError("server is down")

    monkeypatch.setattr(mlflow.MlflowClient, "log_artifacts", fail)
    with pytest.raises(TrackingError, match="h5-abc123"):
        tracker.log(CARD, {})
    client = mlflow.MlflowClient(tracking_uri=tracker._tracking_uri)
    experiment = client.get_experiment_by_name("forecasts")
    assert client.search_runs([experiment.experiment_id])[0].info.status == "FAILED"


def test_unsafe_artifact_name_is_not_written(tracker: MlflowTracker, tmp_path: Path) -> None:
    with pytest.raises(TrackingError):
        tracker.log(CARD, {"../escape": b"x"})


def test_a_model_is_logged_once_however_often_it_is_tried(
    tracker: MlflowTracker, monkeypatch: pytest.MonkeyPatch
) -> None:
    mlflow: Any = pytest.importorskip("mlflow")
    with monkeypatch.context() as broken:

        def fail(*_: object, **__: object) -> None:
            raise ConnectionError("server is down")

        broken.setattr(mlflow.MlflowClient, "log_artifacts", fail)
        with pytest.raises(TrackingError):
            tracker.log_once(CARD, {})
    assert tracker.log_once(CARD, {"weights.txt": b"tree"}) is True
    assert tracker.log_once(CARD, {"weights.txt": b"tree"}) is False
    client = mlflow.MlflowClient(tracking_uri=tracker._tracking_uri)
    experiment = client.get_experiment_by_name("forecasts")
    (run,) = client.search_runs([experiment.experiment_id])
    assert run.info.status == "FINISHED"
