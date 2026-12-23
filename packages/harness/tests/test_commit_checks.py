"""The commit hook runs the right checks, and the core stays clear of outside services."""

import configparser
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
GIT = shutil.which("git") or "git"

# Stands in for scripts/lint.sh: records each call, and fails the part named in $FAIL.
FAKE_LINT = '#!/bin/sh\necho "$*" >>calls.log\n[ "$1" != "$FAIL" ]\n'


def git(repo: Path, *args: str, fail: str = "") -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env |= {"FAIL": fail, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    env |= {f"GIT_{who}_NAME": "t" for who in ("AUTHOR", "COMMITTER")}
    env |= {f"GIT_{who}_EMAIL": "t@example.com" for who in ("AUTHOR", "COMMITTER")}
    return subprocess.run(  # noqa: S603 - our own arguments, no shell
        [GIT, *args], cwd=repo, env=env, capture_output=True, text=True
    )


def staged(tmp_path: Path, path: str) -> Path:
    """A new repository with the real hook turned on and `path` ready to commit."""
    assert git(tmp_path, "init", "--quiet").returncode == 0
    (tmp_path / ".githooks").mkdir()
    shutil.copy(ROOT / ".githooks/pre-commit", tmp_path / ".githooks/pre-commit")
    (tmp_path / "scripts").mkdir(exist_ok=True)
    (tmp_path / "scripts/lint.sh").write_text(FAKE_LINT)
    for script in (".githooks/pre-commit", "scripts/lint.sh"):
        (tmp_path / script).chmod(0o755)
    assert git(tmp_path, "config", "core.hooksPath", ".githooks").returncode == 0
    (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
    if not (tmp_path / path).exists():
        (tmp_path / path).write_text("x\n")
    assert git(tmp_path, "add", "--", path).returncode == 0
    return tmp_path


@pytest.mark.parametrize(
    ("path", "parts"),
    [
        ("README.md", []),
        ("packages/harness/src/harness/a.py", ["python"]),
        (".importlinter", ["python"]),
        ("uv.lock", ["python"]),
        ("apps/web/src/a.ts", ["web"]),
        ("scripts/a.sh", ["infra"]),
        (".github/workflows/a.yml", ["infra"]),
        ("vendor/thing/a.txt", ["licenses"]),
    ],
)
def test_hook_runs_only_the_parts_a_commit_touches(
    tmp_path: Path, path: str, parts: list[str]
) -> None:
    repo = staged(tmp_path, path)

    assert git(repo, "commit", "--quiet", "-m", "x").returncode == 0
    assert (repo / "calls.log").read_text().splitlines() == ["secrets --staged", *parts]


@pytest.mark.parametrize(
    ("part", "path"),
    [("secrets", "README.md"), ("python", "a.py"), ("web", "apps/web/a.ts")],
)
def test_a_failing_check_stops_the_commit(tmp_path: Path, part: str, path: str) -> None:
    repo = staged(tmp_path, path)

    assert git(repo, "commit", "--quiet", "-m", "x", fail=part).returncode != 0
    assert git(repo, "rev-parse", "--verify", "HEAD").returncode != 0, "nothing was committed"


def test_the_core_may_not_import_servers_databases_or_llm_clients() -> None:
    rules = configparser.ConfigParser()
    rules.read(ROOT / ".importlinter")
    forbidden = set(rules["importlinter:contract:core"]["forbidden_modules"].split())

    assert {"fastapi", "redis", "sqlalchemy", "asyncpg", "google", "openai"} <= forbidden
    assert rules["importlinter"].getboolean("include_external_packages")


def test_a_banned_import_is_named_before_the_style_checks_can_stop(tmp_path: Path) -> None:
    """`import redis` alone is an unused import too, and that message says nothing of the rule."""
    (tmp_path / "scripts/lib").mkdir(parents=True)
    for script in ("scripts/lint.sh", "scripts/lib/common.sh"):
        shutil.copy(ROOT / script, tmp_path / script)
    uv = tmp_path / "bin/uv"
    uv.parent.mkdir()
    uv.write_text('#!/bin/sh\ncase "$*" in\n*lint-imports) echo RULE ;;\n*ruff*) exit 1 ;;\nesac\n')
    uv.chmod(0o755)
    env = os.environ | {"PATH": f"{uv.parent}{os.pathsep}{os.environ['PATH']}"}

    run = subprocess.run(  # noqa: S603 - our own script
        [tmp_path / "scripts/lint.sh", "python"], env=env, capture_output=True, text=True
    )

    assert run.returncode != 0
    assert "RULE" in run.stdout
