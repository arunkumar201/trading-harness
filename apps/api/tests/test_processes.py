"""The four processes, started for real: ready, then a clean stop on SIGTERM."""

from __future__ import annotations

import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest

NAMES = ("api", "market", "core", "worker")

# A work function that a real one must never look like, with shorter limits than the real ones.
BAD_WORK = """
import asyncio, sys, time
from harness_api import runtime
from harness_api.settings import Settings

async def work(process):
    {body}

runtime._STOP_SECONDS, runtime._EXIT_SECONDS = 0.2, 1.5
runtime.run("bad", work, Settings(), int(sys.argv[1]))
"""


class Started:
    def __init__(self, arguments: list[str], port: int, env: dict[str, str], log: Path) -> None:
        self.port, self.log = port, log
        with log.open("w") as output:
            self.process = subprocess.Popen(  # noqa: S603 - our own commands
                [sys.executable, *arguments], env=env, stdout=output, stderr=output
            )

    def status(self, path: str = "/readyz") -> int | None:
        try:
            return httpx.get(f"http://127.0.0.1:{self.port}{path}", timeout=5).status_code
        except httpx.TransportError:
            return None

    def wait_for(self, status: int, path: str = "/readyz") -> None:
        deadline = time.monotonic() + 90  # the computer that runs the tests may be busy
        while self.status(path) != status:
            assert self.process.poll() is None, self.log.read_text()
            assert time.monotonic() < deadline, self.log.read_text()
            time.sleep(0.1)

    def stop(self) -> int:
        self.process.send_signal(signal.SIGTERM)
        return self.process.wait(timeout=30)


Start = Callable[..., Started]


@pytest.fixture
def start(database_url: str, tmp_path: Path) -> Iterator[Start]:
    running: list[Started] = []

    def _start(name: str, script: str | None = None, database: str = database_url) -> Started:
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        env = {
            "DATABASE_URL": database,
            "SAMPLE_MODELS": "false",  # its own tests are in test_sample_models.py
            "CORE_SECRET": "test-only-" + "x" * 32,
            f"{name.upper()}_PORT": str(port),
        }
        arguments = ["-m", f"harness_api.{name}"]
        if script is not None:
            arguments = ["-c", script, str(port)]
        elif name == "api":
            arguments = ["-m", "harness_api", "--port", str(port)]
        running.append(Started(arguments, port, env, tmp_path / f"{name}.log"))
        return running[-1]

    yield _start
    for started in running:
        started.process.kill()
        started.process.wait()


@pytest.mark.parametrize(
    "database", ["database_url", pytest.param("empty_postgres", marks=pytest.mark.integration)]
)
def test_the_four_processes_start_together_and_stop_alone(
    start: Start, database: str, request: pytest.FixtureRequest
) -> None:
    database_url = request.getfixturevalue(database)
    # core runs on PostgreSQL only. All start on one new database, which they all migrate.
    names = [n for n in NAMES if n != "core" or database_url.startswith("postgresql")]
    running = {name: start(name, database=database_url) for name in names}
    for started in running.values():
        started.wait_for(200)
        assert started.status("/healthz") == 200
    assert running["worker"].status("/metrics") == 200  # Prometheus reads it

    assert running.pop("worker").stop() == 0
    assert {started.status() for started in running.values()} == {200}
    for name, started in running.items():
        assert started.stop() == 0, name


def test_a_process_is_alive_but_not_ready_until_its_work_says_so(start: Start) -> None:
    started = start("bad", BAD_WORK.format(body="await process.stop.wait()"))
    started.wait_for(200, "/healthz")
    assert started.status() == 503
    assert started.stop() == 0


@pytest.mark.parametrize("body", ["raise RuntimeError('broken')", "process.ready()"])
def test_work_that_fails_or_ends_by_itself_is_an_error(start: Start, body: str) -> None:
    assert start("bad", BAD_WORK.format(body=body)).process.wait(timeout=30) == 1


@pytest.mark.parametrize(
    ("body", "logged"),
    [
        ("await asyncio.sleep(60)", "process_failed"),
        ("await process.stop.wait(); time.sleep(60)", "process_stop_timed_out"),
        ("await asyncio.to_thread(time.sleep, 60)", "process_stop_timed_out"),
    ],
)
def test_work_that_does_not_stop_is_ended_in_time(start: Start, body: str, logged: str) -> None:
    started = start("bad", BAD_WORK.format(body=body))
    started.wait_for(200, "/healthz")
    asked = time.monotonic()
    assert started.stop() == 1
    assert time.monotonic() - asked < 10
    assert logged in started.log.read_text()
