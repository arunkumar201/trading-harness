"""What a restore needs of the API, without Docker. infra/backup/test.sh does the whole of it."""

import os
import runpy
import shutil
import sqlite3
import subprocess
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


@pytest.mark.parametrize("image", ["missing", "old", "new"])
def test_a_restore_checks_with_an_image_that_reads_the_accounts(tmp_path: Path, image: str) -> None:
    """An older image, whose finished orders have no rows of their own, can't run the check."""
    shutil.copytree(ROOT / "scripts", tmp_path / "scripts")
    docker = tmp_path / "bin/docker"
    docker.parent.mkdir()
    docker.write_text(r"""#!/bin/bash
echo "$*" >>"$WORK/log"
case "$*" in
  "volume inspect "* | "container inspect "*) exit 1 ;;
  "image inspect trading-harness/api:"*) [ "$IMAGE" != missing ] ;;
  "run "*harness_api.core.document*) [ "$IMAGE" = new ] ;;
esac
""")
    docker.chmod(0o755)
    (tmp_path / "key").touch()
    done = subprocess.run(  # noqa: S603 - our own script
        [tmp_path / "scripts/restore.sh", "--into", "restored"],
        env=os.environ
        | {
            "PATH": f"{docker.parent}:{os.environ['PATH']}",
            "BACKUP_KEY_FILE": str(tmp_path / "key"),
            "BACKUP_DIR": str(tmp_path / "backups"),
            "WORK": str(tmp_path),
            "IMAGE": image,
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert "No base backup" in done.stderr  # it got past the images
    built = "compose build api" in (tmp_path / "log").read_text().splitlines()
    assert built == (image != "new")
