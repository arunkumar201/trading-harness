"""Optional experiment tracking.

The model registry is the record of truth; a tracker only makes runs easy to compare. Save the
model to the registry first, then call the tracker, catch TrackingError and log it. A tracking
server that is down must never cost a trained model.
"""

from __future__ import annotations

import importlib
import math
import os
import re
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, Final, Protocol

from harness_prediction.registry import CARD_FILE, validate_artifact_name
from harness_prediction.types import ModelCard

_MAX_PARAM_LENGTH: Final = 500
_MAX_LIST_ITEMS: Final = 50
_METRICS_PER_CALL: Final = 1000
_ITEMS_PER_CALL: Final = 100
_UNSAFE_KEY = re.compile(r"[^A-Za-z0-9_\-. :/]")


class TrackingError(RuntimeError):
    """The run was not fully logged. The model itself is not affected."""


class RunTracker(Protocol):
    """Receives every trained model for comparison between runs."""

    def log(self, card: ModelCard, artifacts: dict[str, bytes]) -> None:
        """Log one model. May raise TrackingError; callers must handle it and carry on."""
        ...


class NullTracker:
    """Tracks nothing. The default when no tracking server is configured."""

    def log(self, card: ModelCard, artifacts: dict[str, bytes]) -> None:
        """Do nothing."""


class MlflowTracker:
    """Logs each model as one MLflow run named after its model id.

    With a database ``tracking_uri``, MLflow puts artifacts in ``./mlruns`` of the current
    directory unless ``artifact_location`` is given. That setting only applies when the experiment
    is first created. ``log`` makes a new run each time, ``log_once`` only one for each model.

    The mlflow-skinny package can only talk to a tracking server (``http://...``). A ``sqlite:///``
    URI needs the full mlflow package.

    MLflow's usage telemetry is switched off unless MLFLOW_DISABLE_TELEMETRY is already set.
    """

    def __init__(
        self, tracking_uri: str, experiment: str, *, artifact_location: str | None = None
    ) -> None:
        os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
        try:
            mlflow = importlib.import_module("mlflow")
        except ImportError as error:
            raise TrackingError(
                "MLflow is not installed. Install it with: pip install 'harness-prediction[mlflow]'"
            ) from error
        self._mlflow: Any = mlflow
        self._tracking_uri = tracking_uri
        self._experiment = experiment
        self._artifact_location = artifact_location

    def log(self, card: ModelCard, artifacts: dict[str, bytes]) -> None:
        """Log params, metrics, tags and artifacts. Raises TrackingError on any failure."""
        try:
            self._log(card, artifacts)
        except Exception as error:
            raise TrackingError(
                f"could not log model {card.model_id} to MLflow: {error}"
            ) from error

    def log_once(self, card: ModelCard, artifacts: dict[str, bytes]) -> bool:
        """Log a model unless a finished run has it. For retries; two at once can still both log.

        What an attempt that broke off left behind is removed first. Raises TrackingError.
        """
        try:
            client = self._mlflow.MlflowClient(tracking_uri=self._tracking_uri)
            earlier = client.search_runs(
                [self._experiment_id(client)], f"tags.model_id = '{card.model_id}'"
            )
            if any(run.info.status == "FINISHED" for run in earlier):
                return False
            for run in earlier:
                client.delete_run(run.info.run_id)
        except Exception as error:
            raise TrackingError(
                f"could not look for model {card.model_id} in MLflow: {error}"
            ) from error
        self.log(card, artifacts)
        return True

    def _log(self, card: ModelCard, artifacts: dict[str, bytes]) -> None:
        for name in artifacts:
            validate_artifact_name(name)
        client = self._mlflow.MlflowClient(tracking_uri=self._tracking_uri)
        run_id = client.create_run(
            self._experiment_id(client), run_name=card.model_id, tags=_tags(card)
        ).info.run_id
        status = "FAILED"
        try:
            entities = self._mlflow.entities
            params = [entities.Param(key, value) for key, value in _params(card).items()]
            for chunk in _chunks(params, _ITEMS_PER_CALL):
                client.log_batch(run_id, params=chunk)
            timestamp = int(card.created_at.timestamp() * 1000)
            metrics = [
                entities.Metric(key, value, timestamp, 0)
                for key, value in flatten_metrics(card.report).items()
            ]
            for chunk in _chunks(metrics, _METRICS_PER_CALL):
                client.log_batch(run_id, metrics=chunk)
            with tempfile.TemporaryDirectory(prefix="harness-mlflow-") as directory:
                for name, content in artifacts.items():
                    (Path(directory) / name).write_bytes(content)
                (Path(directory) / CARD_FILE).write_text(card.model_dump_json(indent=2), "utf-8")
                client.log_artifacts(run_id, directory)
            status = "FINISHED"
        finally:
            client.set_terminated(run_id, status=status)

    def _experiment_id(self, client: Any) -> str:
        found = client.get_experiment_by_name(self._experiment)
        if found is None:
            try:
                return str(
                    client.create_experiment(
                        self._experiment, artifact_location=self._artifact_location
                    )
                )
            except self._mlflow.exceptions.MlflowException:
                # Another process may have created it in the meantime.
                found = client.get_experiment_by_name(self._experiment)
                if found is None:
                    raise
        return str(found.experiment_id)


def flatten_metrics(report: Mapping[str, Any]) -> dict[str, float]:
    """Turn a nested report into ``{"a.b.0.c": number}``.

    Text, booleans, missing and non-finite values are skipped, and so are lists of more than 50
    items, which are series rather than metrics. The full report is always in the card artifact.
    """
    return {
        key: float(value)
        for key, value in _walk("", report)
        if isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
    }


def _walk(prefix: str, value: object) -> Iterator[tuple[str, object]]:
    children: Iterator[tuple[object, object]]
    if isinstance(value, Mapping):
        children = iter(value.items())
    elif isinstance(value, list | tuple):
        if len(value) > _MAX_LIST_ITEMS:
            return
        children = iter(enumerate(value))
    else:
        yield _UNSAFE_KEY.sub("_", prefix), value
        return
    for key, child in children:
        yield from _walk(f"{prefix}.{key}" if prefix else str(key), child)


def _params(card: ModelCard) -> dict[str, str]:
    values: dict[str, object] = {
        "horizon": card.spec.horizon,
        "target": card.spec.target,
        "loss": card.spec.loss,
        "data_source": card.data_source,
        "train_start": card.train_start,
        "train_end": card.train_end,
        "label_end": card.label_end,
        "instruments": card.instruments,
        "rows": card.rows,
        "features": len(card.feature_names),
    }
    values.update((f"settings.{key}", value) for key, value in _walk("", card.settings))
    values.update((f"library.{key}", value) for key, value in _walk("", card.library_versions))
    return {key: str(value)[:_MAX_PARAM_LENGTH] for key, value in values.items()}


def _tags(card: ModelCard) -> dict[str, str]:
    return {
        "model_id": card.model_id,
        "data_kind": card.data_kind.value,
        "status": card.status.value,
        "spec": card.spec.key,
        "data_fingerprint": card.data_fingerprint,
        "feature_fingerprint": card.feature_fingerprint,
        "code_version": card.code_version,
    }


def _chunks[T](items: Sequence[T], size: int) -> Iterator[Sequence[T]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]
