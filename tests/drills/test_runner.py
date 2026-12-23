"""The runner's own rules, checked without Docker.

uv run --all-packages pytest tests/drills
"""

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import run
from cases import CASES, Case
from stack import Failed, Stack


def test_every_docker_command_names_the_drill_own_project_and_settings():
    command = Stack("drill-abc").command("stop", "redis")

    assert command[:4] == ["docker", "compose", "--project-name", "drill-abc"]
    assert "--env-file" in command  # never the .env of the checkout


def test_a_drill_gets_no_settings_from_the_checkout_and_shares_no_network():
    override = Stack("drill-abc").override()

    assert '"env_file": !reset []' in override
    assert '"integrations": !override {"driver": "bridge"}' in override


def test_a_failed_check_is_reported_and_the_stack_is_still_removed(monkeypatch):
    removed = []
    monkeypatch.setattr(Stack, "down", lambda self: removed.append(self.project))
    monkeypatch.setattr(Stack, "compose", lambda self, *a, **k: "")

    def broken(stack):
        raise Failed("orders were not refused")

    assert run.run_case("drill-abc", "x", Case(broken)) == (False, "orders were not refused")
    assert removed == ["drill-abc"]


def test_a_failed_clean_up_fails_the_case(monkeypatch):
    def leftover(self):
        raise subprocess.CalledProcessError(1, ["down"], "", "busy")

    monkeypatch.setattr(Stack, "down", leftover)

    ok, note = run.run_case("drill-abc", "x", Case(lambda stack: "fine"))

    assert not ok
    assert "not cleaned up" in note


def test_the_table_says_pass_or_fail_for_each_case():
    text = run.table([("redis-lost", True, "kept"), ("two-core", False, "2 orders\nare gone")])

    assert text.splitlines()[1:] == [
        "redis-lost  pass    kept",
        "two-core    FAIL    2 orders are gone",
    ]


def test_the_cases_of_the_ticket_are_all_there():
    assert set(CASES) == {
        "core-killed",
        "two-core",
        "redis-lost",
        "postgres-lost",
        "feed-stopped",
        "ai-slow",
        "worldmonitor-down",
        "worker-killed",
        "disk-full",
    }
