"""One throwaway copy of the app in Docker, which a drill may break. ``local.py`` has one without.

It is its own Compose project with its own name, passwords, ports, network and volumes, so it
can't touch an app that is already running. Every Docker command here names that project.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
INSIDE = Path(__file__).resolve().parent / "inside"
# Only these reach Compose, so that a setting or a key in the shell can't get into a drill.
_PASSED_ON = ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "XDG_RUNTIME_DIR")
APP = ("api", "core", "market")
# A slow part is frozen for the first and runs for the second, in seconds, over and over.
_FROZEN, _RUNNING = 0.7, 0.3


class Failed(Exception):
    """A check did not hold."""


def check(ok: object, what: str) -> None:
    if not ok:
        raise Failed(what)


def wait_for(what: str, ready: Callable[[], object], seconds: float = 60) -> None:
    deadline = time.monotonic() + seconds
    while True:
        try:
            if ready():
                return
        except (httpx.HTTPError, subprocess.CalledProcessError, KeyError, ValueError):
            pass
        if time.monotonic() > deadline:
            raise Failed(f"waited {seconds:g}s and still not true: {what}")
        time.sleep(1)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class Stack:
    def __init__(
        self,
        project: str,
        *,
        env: dict[str, str] | None = None,
        stand_ins: bool = False,
        small_disk: bool = False,
    ) -> None:
        self.project = project
        self.api_port, self.core_port, self.prometheus_port = free_port(), free_port(), free_port()
        self.token = secrets.token_hex(24)
        self._core_secret = secrets.token_hex(24)
        self.alerts: list[str] = []
        """What the case found out about its alerts, for the table."""
        self._folder = Path(tempfile.mkdtemp(prefix=f"{project}-"))
        self._settings = {
            "IMAGE_TAG": project,
            "API_PORT": str(self.api_port),
            "PROMETHEUS_PORT": str(self.prometheus_port),
            # The default is the folder with the real backups.
            "BACKUP_DIR": str(self._folder / "backup"),
            "POSTGRES_PASSWORD": secrets.token_hex(16),
            "APP_DB_PASSWORD": secrets.token_hex(16),
            "MIGRATION_DB_PASSWORD": secrets.token_hex(16),
            "MONITOR_DB_PASSWORD": secrets.token_hex(16),
            "REDIS_PASSWORD": secrets.token_hex(16),
            "GRAFANA_ADMIN_PASSWORD": secrets.token_hex(16),
        }
        self._app_env = {
            "HARNESS_API_TOKEN": self.token,
            "CORE_SECRET": self._core_secret,
            "SAMPLE_MODELS": "false",  # training would keep the worker busy for minutes
            "PRACTICE_FILLS": "false",  # the drills count on orders that wait
            **(env or {}),
        }
        self._stand_ins = stand_ins
        self._small_disk = small_disk
        self.http = httpx.Client(
            base_url=f"http://127.0.0.1:{self.api_port}",
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=40,
        )
        self.core = self._core_client(self.core_port)
        """Straight to core, as the API does it."""

    def _core_client(self, port: int) -> httpx.Client:
        return httpx.Client(
            base_url=f"http://127.0.0.1:{port}",
            headers={"Authorization": f"Bearer {self._core_secret}"},
            timeout=40,
        )

    # --- Docker ---------------------------------------------------------------------------------

    def override(self) -> str:
        """What a drill changes in compose.yaml. JSON is YAML too, apart from the !tags."""
        services: dict[str, Any] = {}
        for name in (*APP, "worker"):
            services[name] = {"env_file": "!reset []", "environment": self._app_env}
            if self._stand_ins:
                services[name] |= {
                    "command": ["python", "/drill/stand_ins.py", name],
                    "volumes": [f"{INSIDE}:/drill:ro"],
                }
        services["core"]["ports"] = [f"127.0.0.1:{self.core_port}:8001"]
        # The app's own network for WorldMonitor is shared by name. A drill gets its own.
        file: dict[str, Any] = {
            "services": services,
            "networks": {"integrations": f"!override {json.dumps({'driver': 'bridge'})}"},
        }
        if self._small_disk:
            # A disk in memory, small enough to fill. The second container keeps it mounted,
            # or it would be emptied when PostgreSQL restarts.
            roles = f"{ROOT}/infra/postgres/roles.sh:/docker-entrypoint-initdb.d/10-roles.sh:ro"
            services["postgres"] = {
                "volumes": f"!override {json.dumps(['disk:/var/lib/postgresql', roles])}"
            }
            services["disk"] = {
                "image": f"trading-harness/api:{self.project}",
                "command": ["sleep", "infinity"],
                "network_mode": "none",
                "volumes": ["disk:/disk"],
            }
            file["volumes"] = {
                "disk": {"driver_opts": {"type": "tmpfs", "device": "tmpfs", "o": "size=200m"}}
            }
        text = json.dumps(file, indent=2)
        # Put the tags where YAML reads them: before the value, not inside a string.
        for tagged in _tagged(file):
            tag, value = tagged.split(" ", 1)
            text = text.replace(json.dumps(tagged), f"{tag} {value}")
        return text

    def command(self, *arguments: str) -> list[str]:
        (self._folder / "backup").mkdir(exist_ok=True)
        (self._folder / "override.yaml").write_text(self.override())
        (self._folder / "env").write_text(
            "".join(f"{name}={value}\n" for name, value in self._settings.items())
        )
        return [
            "docker",
            "compose",
            "--project-name",
            self.project,
            "--env-file",
            str(self._folder / "env"),
            "--file",
            str(ROOT / "compose.yaml"),
            "--file",
            str(self._folder / "override.yaml"),
            *arguments,
        ]

    def compose(self, *arguments: str, timeout: float = 600) -> str:
        done = subprocess.run(  # noqa: S603 - our own arguments
            self.command(*arguments),
            env={name: os.environ[name] for name in _PASSED_ON if name in os.environ},
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if done.returncode:
            raise subprocess.CalledProcessError(
                done.returncode, arguments, done.stdout, done.stderr
            )
        return done.stdout

    def build(self) -> None:
        self.compose("build", "api", "postgres", timeout=1800)

    def remove_images(self) -> None:
        for name in ("api", "postgres"):
            subprocess.run(  # noqa: S603
                ["docker", "image", "rm", f"trading-harness/{name}:{self.project}"],  # noqa: S607
                capture_output=True,
                check=False,
            )
        self._forget()

    def up(self, *services: str) -> None:
        """These and what they depend on. Only PostgreSQL and Redis come by themselves."""
        self.compose("up", "--detach", "--wait", "--wait-timeout", "180", *services)

    def kill(self, service: str) -> None:
        self.compose("kill", "--signal", "KILL", service)

    def stop(self, service: str) -> None:
        self.compose("stop", service)

    def start(self, service: str) -> None:
        self.compose("start", service)

    def pause(self, service: str) -> None:
        self.compose("pause", service)

    def resume(self, service: str) -> None:
        self.compose("unpause", service)

    @contextmanager
    def paused(self, service: str) -> Iterator[None]:
        """Frozen: it is there and takes connections, and never answers."""
        self.pause(service)
        try:
            yield
        finally:
            self.resume(service)

    @contextmanager
    def slow(self, service: str) -> Iterator[None]:
        """Frozen for most of every second, which works on any process and any store."""
        done, errors = threading.Event(), []

        def stutter() -> None:
            try:
                while not done.is_set():
                    with self.paused(service):
                        done.wait(_FROZEN)
                    done.wait(_RUNNING)
            except Exception as error:  # told to the case below, or it would pass at full speed
                errors.append(error)

        thread = threading.Thread(target=stutter)
        thread.start()
        try:
            yield
        finally:
            done.set()
            thread.join()
        if errors:
            raise errors[0]

    def second_core(self) -> httpx.Client:
        """Another core on the same database. The API doesn't know it."""
        port = free_port()
        self.compose("run", "--detach", "--publish", f"127.0.0.1:{port}:8001", "core")
        return self._second(port)

    def _second(self, port: int) -> httpx.Client:
        second = self._core_client(port)
        wait_for("the second core answers", lambda: second.get("/healthz").is_success, 120)
        return second

    @contextmanager
    def without_feed(self) -> Iterator[None]:
        """The provider goes quiet, and the market process stays up."""
        self.stop_feed()
        try:
            yield
        finally:
            self.start_feed()

    def stop_feed(self) -> None:
        self.execute("market", "touch", "/tmp/feed-stopped")  # noqa: S108

    def start_feed(self) -> None:
        self.execute("market", "rm", "/tmp/feed-stopped")  # noqa: S108

    def fill_disk(self) -> None:
        # dd ends with an error when there is no room left, which is what we want.
        fill = "dd if=/dev/zero of=/var/lib/postgresql/drill-filler bs=1M 2>/dev/null || true"
        self.execute("postgres", "sh", "-c", fill)

    def empty_disk(self) -> None:
        self.compose("exec", "--no-TTY", "--user", "root", "disk", "rm", "/disk/drill-filler")

    def execute(self, service: str, *command: str) -> str:
        return self.compose("exec", "--no-TTY", service, *command)

    def sql(self, query: str) -> str:
        return self.execute("postgres", "psql", "-U", "harness", "-d", "harness", "-tAc", query)

    def logs(self) -> str:
        return self.compose("logs", "--tail", "40", *APP, "postgres")

    def down(self) -> None:
        """Remove everything the project made, and make sure that nothing is left."""
        self.http.close()
        self.core.close()
        self.compose("--profile", "*", "down", "--volumes", "--remove-orphans", "--timeout", "5")
        label = f"label=com.docker.compose.project={self.project}"
        for kind in (["ps", "--all"], ["volume", "ls"], ["network", "ls"]):
            left = subprocess.run(  # noqa: S603
                ["docker", *kind, "--quiet", "--filter", label],  # noqa: S607
                capture_output=True,
                text=True,
                check=True,
            ).stdout.split()
            check(not left, f"the drill left something behind: docker {' '.join(kind)}: {left}")
        self._forget()

    def _forget(self) -> None:
        shutil.rmtree(self._folder, ignore_errors=True)  # it holds the drill's passwords

    # --- the app --------------------------------------------------------------------------------

    def get(self, path: str) -> Any:
        response = self.http.get(path)
        response.raise_for_status()
        return response.json()

    def alert_fires(
        self,
        *names: str,
        job: str | None = None,
        seconds: float = 180,
        meanwhile: Callable[[], object] = lambda: None,
    ) -> None:
        """Wait for Prometheus to raise one of the app's own alerts, from infra/observability.

        ``job`` matters: ServiceDown is also raised for every part that a drill didn't start.
        """
        found: list[str] = []

        def firing() -> bool:
            meanwhile()
            found[:] = self._firing(names, job)
            return bool(found)

        wait_for(f"the {' or '.join(names)} alert fires", firing, seconds)
        self.alerts.append(f"{found[0]} raised")

    def alert_ends(self, *names: str, job: str | None = None) -> None:
        """Mended, so it must stop. One that never stops says nothing about the failure."""
        wait_for(f"the {' or '.join(names)} alert ends", lambda: not self._firing(names, job), 120)

    def _firing(self, names: tuple[str, ...], job: str | None) -> list[str]:
        url = f"http://127.0.0.1:{self.prometheus_port}/api/v1/alerts"
        return [
            alert["labels"]["alertname"]
            for alert in httpx.get(url, timeout=5).json()["data"]["alerts"]
            if alert["state"] == "firing"
            and alert["labels"]["alertname"] in names
            and job in (None, alert["labels"].get("job"))
        ]


def _tagged(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [found for item in value.values() for found in _tagged(item)]
    return [value] if isinstance(value, str) and value.startswith(("!reset ", "!override ")) else []
