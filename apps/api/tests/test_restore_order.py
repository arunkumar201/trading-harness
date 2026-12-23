"""The order of infra/backup/test.sh, so a change of the API can't break the restore test."""

import runpy
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[3]


def test_the_restore_test_can_still_place_its_orders(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # As in the image: /app belongs to root and its data folder is a link to the writable one.
    app, writable = tmp_path / "app", tmp_path / "writable"
    app.mkdir()
    writable.mkdir()
    (app / "data").symlink_to(writable)
    monkeypatch.chdir(app)
    monkeypatch.setenv("HARNESS_API_TOKEN", "restore-test-token-of-this-run")
    monkeypatch.setenv("RESEARCH_IN_API", "false")
    place = runpy.run_path(str(ROOT / "infra/backup/sample_order.py"))["main"]
    place(0)
    place(1)
    assert [path.name for path in app.iterdir()] == ["data"]
    assert (writable / "monitoring.db").exists()
    with sqlite3.connect(writable / "harness.db") as db:
        assert db.execute("SELECT count(*) FROM paper_orders").fetchone() == (2,)


def test_the_image_keeps_the_data_folder_where_its_user_may_write() -> None:
    image = (ROOT / "infra/docker/api.Dockerfile").read_text()
    assert "ln -s /data /app/data" in image
    assert "\nUSER 10001\n" in image
