"""One throwaway copy of the app in Docker, which a drill may break.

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
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
INSIDE = Path(__file__).resolve().parent / "inside"
# Only these reach Compose, so that a setting or a key in the shell can't get into a drill.
_PASSED_ON = ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "XDG_RUNTIME_DIR")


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
        self.api_port, self.prometheus_port = free_port(), free_port()
        self.token = secrets.token_hex(24)
        self._settings = {
            "IMAGE_TAG": project,
            "API_PORT": str(self.api_port),
            "PROMETHEUS_PORT": str(self.prometheus_port),
            "POSTGRES_PASSWORD": secrets.token_hex(16),
            "APP_DB_PASSWORD": secrets.token_hex(16),
            "MONITOR_DB_PASSWORD": secrets.token_hex(16),
            "REDIS_PASSWORD": secrets.token_hex(16),
            "GRAFANA_ADMIN_PASSWORD": secrets.token_hex(16),
        }
        self._app_env = {"HARNESS_API_TOKEN": self.token, **(env or {})}
        self._stand_ins = stand_ins
        self._small_disk = small_disk
        self._folder = Path(tempfile.mkdtemp(prefix=f"{project}-"))
        self.http = httpx.Client(
            base_url=f"http://127.0.0.1:{self.api_port}",
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=40,
        )

    # --- Docker ---------------------------------------------------------------------------------

    def override(self) -> str:
        """What a drill changes in compose.yaml. JSON is YAML too, apart from the !tags."""
        app: dict[str, Any] = {"env_file": "!reset []", "environment": self._app_env}
        api = dict(app)
        worker = dict(app)
        if self._stand_ins:
            mount = [f"{INSIDE}:/drill:ro"]
            api |= {"command": ["python", "/drill/stand_ins.py", "api"], "volumes": mount}
            worker |= {"command": ["python", "/drill/stand_ins.py", "worker"], "volumes": mount}
        services: dict[str, Any] = {"api": api, "worker": worker}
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

    def up(self, *services: str) -> None:
        self.compose("up", "--detach", "--wait", "--wait-timeout", "180", *services)

    def run_second_api(self) -> httpx.Client:
        """Another copy of the API on the same database and Redis."""
        port = free_port()
        self.compose("run", "--detach", "--publish", f"127.0.0.1:{port}:8000", "api")
        second = httpx.Client(
            base_url=f"http://127.0.0.1:{port}", headers=self.http.headers, timeout=40
        )
        wait_for("the second API is ready", lambda: second.get("/readyz").is_success, 120)
        return second

    def execute(self, service: str, *command: str) -> str:
        return self.compose("exec", "--no-TTY", service, *command)

    def sql(self, query: str) -> str:
        return self.execute("postgres", "psql", "-U", "harness", "-d", "harness", "-tAc", query)

    def logs(self, service: str) -> str:
        return self.compose("logs", "--no-log-prefix", service)

    def down(self) -> None:
        """Remove everything the project made, and make sure that nothing is left."""
        self.http.close()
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
        shutil.rmtree(self._folder, ignore_errors=True)  # it holds the drill's passwords

    # --- the app --------------------------------------------------------------------------------

    def get(self, path: str) -> Any:
        response = self.http.get(path)
        response.raise_for_status()
        return response.json()

    def alert_fires(self, name: str) -> None:
        """Wait for Prometheus to raise the app's own alert, from infra/observability."""

        def firing() -> bool:
            url = f"http://127.0.0.1:{self.prometheus_port}/api/v1/alerts"
            alerts = httpx.get(url, timeout=5).json()["data"]["alerts"]
            return any(a["labels"]["alertname"] == name and a["state"] == "firing" for a in alerts)

        wait_for(f"the {name} alert fires", firing, 180)


def _tagged(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [found for item in value.values() for found in _tagged(item)]
    return [value] if isinstance(value, str) and value.startswith(("!reset ", "!override ")) else []
