"""The runner's own rules, checked without Docker. The last test starts real processes, and is
skipped where PostgreSQL or Redis isn't installed.

uv run --all-packages pytest tests/drills
"""

import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import run
import stack as stacks
from cases import CASES, Case
from local import LocalStack, tool
from stack import ROOT, Failed, Stack


@pytest.fixture(autouse=True)
def _own_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    for parent in (tmp_path, tmp_path.parent, tmp_path.parent.parent):
        parent.chmod(0o711)  # PostgreSQL runs as a user of its own when the tests run as root


class Recorder(Stack):
    """Writes down what would have gone to Docker."""

    done: list[tuple[str, ...]]

    def compose(self, *arguments: str, timeout: float = 600) -> str:
        self.__dict__.setdefault("done", []).append(arguments)
        return ""


def test_every_docker_command_names_the_drill_own_project_and_settings():
    command = Stack("drill-abc").command("stop", "redis")

    assert command[:4] == ["docker", "compose", "--project-name", "drill-abc"]
    assert "--env-file" in command  # never the .env of the checkout


def test_a_drill_gets_no_settings_from_the_checkout_and_shares_no_network():
    override = Stack("drill-abc").override()

    assert '"env_file": !reset []' in override
    assert '"integrations": !override {"driver": "bridge"}' in override


def test_compose_accepts_the_override_of_every_kind_of_case():
    if not shutil.which("docker"):
        pytest.skip("no docker command")
    for options in ({}, {"stand_ins": True}, {"small_disk": True}):
        drill = Stack("drill-abc", **options)
        config = json.loads(drill.compose("--profile", "*", "config", "--format", "json"))
        services = config["services"]

        assert config["name"] == "drill-abc"
        for name in ("api", "core", "market", "worker"):
            assert services[name]["image"] == "trading-harness/api:drill-abc"
            assert len(services[name]["environment"]["CORE_SECRET"]) >= 32
            command = services[name]["command"] or []
            assert ("/drill/stand_ins.py" in command) == ("stand_ins" in options)
        assert services["api"]["environment"]["CORE_URL"] == "http://core:8001"
        assert [p["target"] for p in services["core"]["ports"]] == [8001]
        assert not config["networks"]["integrations"].get("external")
        kept = [v["source"] for v in services["postgres"]["volumes"]]
        assert str(ROOT / "backups") not in kept, "a drill would write to the real backups"


def test_paused_wakes_the_part_up_even_when_the_case_fails():
    drill = Recorder("drill-abc")
    with pytest.raises(Failed), drill.paused("redis"):
        raise Failed("no")

    assert drill.done == [("pause", "redis"), ("unpause", "redis")]


def test_slow_freezes_again_and_again_and_ends_awake(monkeypatch):
    monkeypatch.setattr(stacks, "_FROZEN", 0.01)
    monkeypatch.setattr(stacks, "_RUNNING", 0.01)
    drill = Recorder("drill-abc")
    with drill.slow("postgres"):
        time.sleep(0.3)

    assert len(drill.done) >= 4
    assert drill.done == [("pause", "postgres"), ("unpause", "postgres")] * (len(drill.done) // 2)


def test_slow_that_could_not_slow_anything_is_a_failure(monkeypatch):
    def broken(self, service):
        raise Failed("no such container")

    monkeypatch.setattr(Stack, "pause", broken)
    with pytest.raises(Failed, match="no such container"), Stack("drill-abc").slow("redis"):
        pass


def answer_with(monkeypatch, *alerts):
    body = {"data": {"alerts": [{"labels": labels, "state": state} for labels, state in alerts]}}

    class Answer:
        def json(self):
            return body

    monkeypatch.setattr(stacks.httpx, "get", lambda *a, **k: Answer())


def test_an_alert_counts_only_for_the_part_that_was_broken(monkeypatch):
    drill = Stack("drill-abc")
    worker = {"alertname": "ServiceDown", "job": "worker"}
    market = {"alertname": "ServiceDown", "job": "market"}

    answer_with(monkeypatch, (worker, "firing"), (market, "pending"))
    with pytest.raises(Failed, match="ServiceDown alert fires"):
        drill.alert_fires("ServiceDown", job="market", seconds=0)
    assert drill.alerts == []

    answer_with(monkeypatch, (worker, "firing"), (market, "firing"))
    drill.alert_fires("RedisDown", "ServiceDown", job="market", seconds=0)
    assert drill.alerts == ["ServiceDown raised"]


def test_without_docker_no_alert_is_said_to_be_raised():
    drill = LocalStack("drill-abc")
    drill.alert_fires("RedisDown", job="redis")

    assert drill.alerts == ["RedisDown NOT CHECKED, no Prometheus"]


def test_a_case_must_check_an_alert_or_say_why_not(monkeypatch):
    monkeypatch.setattr(run, "keep_logs", lambda *_: None)

    def run_one(case: Case) -> tuple[bool, str, str]:
        return run.run_case("drill-abc", "x", case, Silent)

    ok, note, _ = run_one(Case(lambda stack: "fine"))
    assert not ok and "neither checked an alert" in note
    assert run_one(Case(lambda stack: "fine", "none exists")) == (True, "fine", "none exists")


def test_the_reasons_for_no_alert_still_hold():
    """When this fails, somebody added what was missing: check it in the drill now."""
    watched = (ROOT / "infra/observability/prometheus.yml").read_text()
    rules = (ROOT / "infra/observability/alerts.yml").read_text()

    assert "job_name: core" not in watched, "core-killed and core-paused"
    assert "dns_sd_configs: [{ names: [worker]" in watched, "worker-killed"
    raised = [line.split(":")[1].strip() for line in rules.splitlines() if "- alert:" in line]
    assert raised == [
        "ServiceDown",
        "ApiErrors",
        "ApiSlow",
        "PostgresDown",
        "RedisDown",
        "RedisNearlyFull",
    ]


class Silent(Stack):
    def down(self) -> None:
        self._forget()


def test_a_failed_check_is_reported_and_the_stack_is_still_removed(monkeypatch):
    removed = []
    monkeypatch.setattr(Stack, "down", lambda self: removed.append(self.project))
    monkeypatch.setattr(Stack, "compose", lambda self, *a, **k: "")

    def broken(stack):
        raise Failed("orders were not refused")

    assert run.run_case("drill-abc", "x", Case(broken)) == (
        False,
        "orders were not refused",
        "",
    )
    assert removed == ["drill-abc"]


def test_a_failed_clean_up_fails_the_case(monkeypatch):
    def leftover(self):
        raise subprocess.CalledProcessError(1, ["down"], "", "busy")

    monkeypatch.setattr(Stack, "down", leftover)

    ok, note, _ = run.run_case("drill-abc", "x", Case(lambda stack: "fine", "none exists"))

    assert not ok
    assert "not cleaned up" in note


def test_the_table_says_pass_or_fail_for_each_case():
    text = run.table(
        [("redis-lost", True, "kept", "raised"), ("two-core", False, "2 orders\nare gone", "none")]
    )

    assert text.splitlines()[1:] == [
        "redis-lost  pass    kept | raised",
        "two-core    FAIL    2 orders are gone | none",
    ]


def test_the_cases_of_the_ticket_are_all_there():
    ticket = {"core-killed", "two-core", "redis-lost", "postgres-lost", "feed-stopped", "ai-slow"}
    ticket |= {"worldmonitor-down", "worker-killed", "disk-full"}

    assert ticket < set(CASES)
    for store in ("redis", "postgres"):
        assert {f"{store}-lost", f"{store}-paused", f"{store}-slow"} < set(CASES)


def installed() -> bool:
    try:
        return all(tool(name) for name in ("initdb", "postgres", "psql", "redis-server"))
    except Failed:
        return False


@pytest.mark.skipif(not installed(), reason="needs PostgreSQL and Redis on this computer")
def test_the_drill_notices_that_the_lease_check_is_gone(monkeypatch):
    monkeypatch.setattr(run, "keep_logs", lambda *_: None)
    made: list[LocalStack] = []

    def make(*arguments, **options) -> LocalStack:
        made.append(LocalStack(*arguments, **options))
        return made[-1]

    case = Case(CASES["two-core"].run, "none", env={"DRILL_PLANT": "no-lease"}, stand_ins=True)
    ok, note, _ = run.run_case("drill-test", "two-core", case, make)

    assert not ok
    assert "a second core took an order" in note, note
    (drill,) = made
    assert not drill._running and not drill._folder.exists(), "something was left behind"
