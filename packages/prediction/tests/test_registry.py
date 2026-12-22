from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from harness_prediction.registry import (
    FileModelRegistry,
    InvalidNameError,
    ModelExistsError,
    ModelIntegrityError,
    ModelNotFoundError,
)
from harness_prediction.types import (
    DataKind,
    ForecastSpec,
    ModelCard,
    ModelStatus,
    ReleaseCheck,
)

ARTIFACTS = {"expected_return.txt": b"tree\r\n\x00\xff", "calibration.json": b"{}"}


def make_card(model_id: str = "h5-abc123", **changes: Any) -> ModelCard:
    values: dict[str, Any] = {
        "model_id": model_id,
        "created_at": datetime(2026, 1, 5, tzinfo=UTC),
        "spec": ForecastSpec(horizon=5, target=0.03, loss=0.03),
        "status": ModelStatus.EXPERIMENTAL,
        "data_kind": DataKind.REAL,
        "data_source": "bhavcopy",
        "data_fingerprint": "d1",
        "train_start": date(2020, 1, 1),
        "train_end": date(2025, 12, 1),
        "label_end": date(2025, 12, 8),
        "instruments": 200,
        "rows": 100_000,
        "feature_names": ("ret_5", "vol_20"),
        "feature_fingerprint": "f1",
        "settings": {"trees": 200},
        "library_versions": {"lightgbm": "4.5"},
        "code_version": "c1",
        "checks": (ReleaseCheck(name="beats_baseline", passed=True, detail="ok"),),
        "report": {"rank_ic": 0.03},
    }
    return ModelCard(**(values | changes))


@pytest.fixture
def registry(tmp_path: Path) -> FileModelRegistry:
    return FileModelRegistry(tmp_path / "models")


def test_round_trip_leaves_no_temporary_files(registry: FileModelRegistry, tmp_path: Path) -> None:
    registry.save(make_card(), ARTIFACTS)
    assert registry.load("h5-abc123") == (make_card(), ARTIFACTS)
    assert registry.card("h5-abc123") == make_card()
    assert [path.name for path in (tmp_path / "models").iterdir()] == ["h5-abc123"]


def test_models_are_immutable(registry: FileModelRegistry) -> None:
    registry.save(make_card(), ARTIFACTS)
    registry.save(make_card(), dict(reversed(ARTIFACTS.items())))
    with pytest.raises(ModelExistsError):
        registry.save(make_card(), {**ARTIFACTS, "calibration.json": b"[]"})
    with pytest.raises(ModelExistsError):
        registry.save(make_card(rows=1), ARTIFACTS)
    assert registry.load("h5-abc123") == (make_card(), ARTIFACTS)


def test_failed_save_leaves_nothing(
    registry: FileModelRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(_: int) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", fail)
    with pytest.raises(OSError, match="disk full"):
        registry.save(make_card(), ARTIFACTS)
    assert list((tmp_path / "models").iterdir()) == []


def test_missing_model(registry: FileModelRegistry) -> None:
    with pytest.raises(ModelNotFoundError):
        registry.load("nope")
    assert registry.list() == []


@pytest.mark.parametrize("file", ["card.json", "calibration.json", "manifest.json"])
@pytest.mark.parametrize("damage", ["edit", "remove"])
def test_tampering_is_detected(
    registry: FileModelRegistry, tmp_path: Path, file: str, damage: str
) -> None:
    registry.save(make_card(), ARTIFACTS)
    path = tmp_path / "models" / "h5-abc123" / file
    if damage == "edit":
        path.write_bytes(path.read_bytes() + b"x")
    else:
        path.unlink()
    with pytest.raises(ModelIntegrityError):
        registry.load("h5-abc123")
    with pytest.raises(ModelIntegrityError):
        registry.save(make_card(), ARTIFACTS)


def test_manifest_cannot_point_outside_the_model(
    registry: FileModelRegistry, tmp_path: Path
) -> None:
    registry.save(make_card(), ARTIFACTS)
    (tmp_path / "secret").write_bytes(b"{}")
    manifest = tmp_path / "models" / "h5-abc123" / "manifest.json"
    manifest.write_text(manifest.read_text().replace("calibration.json", "../../secret"))
    with pytest.raises(ModelIntegrityError, match="invalid manifest"):
        registry.load("h5-abc123")


def test_renamed_model_directory_is_refused(registry: FileModelRegistry, tmp_path: Path) -> None:
    registry.save(make_card(), ARTIFACTS)
    (tmp_path / "models" / "h5-abc123").rename(tmp_path / "models" / "other")
    with pytest.raises(ModelIntegrityError):
        registry.card("other")


BAD_NAMES = [
    "",
    ".",
    "..",
    "../x",
    "/etc/x",
    "a/b",
    "a\\b",
    ".hidden",
    "a\x00",
    "a\n",
    "é",
    "a" * 129,
]


@pytest.mark.parametrize("name", BAD_NAMES)
def test_unsafe_names_are_refused(registry: FileModelRegistry, tmp_path: Path, name: str) -> None:
    with pytest.raises(InvalidNameError):
        registry.load(name)
    with pytest.raises(InvalidNameError):
        registry.save(make_card(name), ARTIFACTS)
    with pytest.raises(InvalidNameError):
        registry.save(make_card(), {name: b""})
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("names", [["card.json"], ["Manifest.json"], ["a.txt", "A.txt"]])
def test_reserved_and_clashing_names_are_refused(
    registry: FileModelRegistry, names: list[str]
) -> None:
    with pytest.raises(InvalidNameError):
        registry.save(make_card(), dict.fromkeys(names, b""))


def test_nan_in_a_card_is_refused_not_hidden(registry: FileModelRegistry) -> None:
    with pytest.raises(ValueError, match="not plain JSON"):
        registry.save(make_card(report={"rank_ic": float("nan")}), ARTIFACTS)


def test_list_filters_sorts_and_skips_damaged(registry: FileModelRegistry, tmp_path: Path) -> None:
    start = datetime(2026, 1, 5, tzinfo=UTC)
    registry.save(make_card("a"), {})
    registry.save(
        make_card("b", created_at=start + timedelta(days=1), status=ModelStatus.APPROVED), {}
    )
    registry.save(
        make_card(
            "c",
            created_at=start + timedelta(days=2),
            data_kind=DataKind.SAMPLE,
            spec=ForecastSpec(horizon=20, target=0.08, loss=0.06),
        ),
        {},
    )
    registry.save(make_card("damaged"), {})
    (tmp_path / "models" / "damaged" / "card.json").write_text("{}")
    (tmp_path / "models" / ".tmp-crashed").mkdir()
    (tmp_path / "models" / "notes.txt").write_text("")

    def ids(**filters: Any) -> list[str]:
        return [card.model_id for card in registry.list(**filters)]

    assert ids() == ["c", "b", "a"]
    assert ids(horizon=5) == ["b", "a"]
    assert ids(status=ModelStatus.APPROVED) == ["b"]
    assert ids(data_kind=DataKind.SAMPLE) == ["c"]


def test_concurrent_saves_of_one_id_have_one_winner(registry: FileModelRegistry) -> None:
    def save(worker: int) -> bool:
        try:
            registry.save(make_card(), {"weights": bytes([worker % 2]) * 10_000})
        except ModelExistsError:
            return False
        return True

    with ThreadPoolExecutor(16) as pool:
        results = list(pool.map(save, range(32)))
    winner = registry.load("h5-abc123")[1]["weights"][0]
    assert results == [worker % 2 == winner for worker in range(32)]
