"""The same throwaway app without Docker: real processes, PostgreSQL and Redis on this computer.

It is for a computer or a CI job that has no Docker. It uses the PostgreSQL and Redis that are
installed, whatever their version, and there is no Prometheus, so its alerts are not checked.
"""

from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

import httpx
from stack import APP, INSIDE, ROOT, Failed, Stack, free_port, wait_for

_PORTS = {"core": "CORE_PORT", "market": "MARKET_PORT", "worker": "WORKER_PORT"}


class LocalStack(Stack):
    def __init__(self, *arguments: Any, **options: Any) -> None:
        super().__init__(*arguments, **options)
        self._ports: dict[str, int] = {}
        self._running: dict[str, subprocess.Popen[bytes]] = {}
        self._spawns: dict[str, Callable[[], subprocess.Popen[bytes]]] = {}
        self._changing = threading.Lock()
        self._closing = threading.Event()
        self._watch: threading.Thread | None = None

    def build(self) -> None:
        for name in ("initdb", "postgres", "createdb", "psql", "redis-server"):
            tool(name)

    def remove_images(self) -> None:
        self._forget()

    def up(self, *services: str) -> None:
        for name in ("postgres", "redis", *services):
            if name in ("postgres", "redis", *APP, "worker") and not self._alive(name):
                self.start(name)
        for name in services:
            if name in self._ports:
                wait_for(f"{name} is ready", lambda name=name: self._ready(name), 120)

    def kill(self, service: str) -> None:
        self._end(service, signal.SIGKILL)

    def stop(self, service: str) -> None:
        self._end(service, signal.SIGINT if service == "postgres" else signal.SIGTERM)

    def start(self, service: str) -> None:
        self._prepare()
        command, env, user = self._how(service)
        self._run(service, lambda: self._spawn(service, command, env, user))
        if service == "postgres":
            wait_for("PostgreSQL answers", self._database)
        if service == "redis":
            wait_for("Redis answers", lambda: _connects(self._ports["redis"]))

    def pause(self, service: str) -> None:
        self._signal(service, signal.SIGSTOP)

    def resume(self, service: str) -> None:
        self._signal(service, signal.SIGCONT)

    def second_core(self) -> httpx.Client:
        port = free_port()
        command, env, user = self._how("core")
        env = env | {"CORE_PORT": str(port)}
        self._run("core-2", lambda: self._spawn("core-2", command, env, user))
        return self._second(port)

    def stop_feed(self) -> None:
        (self._folder / "feed-stopped").touch()

    def start_feed(self) -> None:
        (self._folder / "feed-stopped").unlink()

    def fill_disk(self) -> None:
        with suppress(OSError), (self._folder / "postgres" / "drill-filler").open("wb") as filler:
            while True:  # until there is no room left
                filler.write(bytes(1 << 20))
                filler.flush()

    def empty_disk(self) -> None:
        (self._folder / "postgres" / "drill-filler").unlink()

    def sql(self, query: str) -> str:
        return self._client("psql", "-d", "harness", "-tAc", query)

    def logs(self) -> str:
        found = []
        for log in sorted(self._folder.glob("*.log")):
            found += [f"--- {log.stem}", *log.read_text(errors="replace").splitlines()[-40:]]
        return "\n".join(found)

    def alert_fires(self, *names: str, **_: object) -> None:
        self.alerts.append(f"{' or '.join(names)} NOT CHECKED, no Prometheus")

    def alert_ends(self, *names: str, **_: object) -> None:
        pass

    def down(self) -> None:
        """Stop every process that this stack started, by its id, and remove its folder."""
        self.http.close()
        self.core.close()
        if self._watch is not None:
            self._closing.set()
            self._watch.join()
        for service in reversed(list(self._running)):
            self.resume(service)
            self._end(service, signal.SIGKILL)
        if self._small_disk and os.path.ismount(self._folder / "postgres"):
            subprocess.run(  # noqa: S603
                [tool("umount"), self._folder / "postgres"], check=True, capture_output=True
            )
        self._forget()

    # --- processes ------------------------------------------------------------------------------

    def _prepare(self) -> None:
        """The folder and the ports, once."""
        if self._ports:
            return
        names = ("postgres", "redis", "market", "worker")
        self._ports = {"api": self.api_port, "core": self.core_port}
        self._ports |= {name: free_port() for name in names}
        self._user = "postgres" if os.geteuid() == 0 else None  # it refuses to run as root
        self._folder.chmod(0o711)  # that user goes through it, and can't list it
        data = self._folder / "postgres"
        data.mkdir(mode=0o700)
        if self._small_disk:
            if self._user is None or sys.platform != "linux":
                raise Failed("a small disk needs Docker, or root on Linux")
            subprocess.run(  # noqa: S603
                [tool("mount"), "-t", "tmpfs", "-o", "size=200m", "tmpfs", data],
                check=True,
                capture_output=True,
                text=True,
            )
        password = self._folder / "password"
        password.write_text(self._settings["POSTGRES_PASSWORD"])
        if self._user:
            shutil.chown(data, self._user)
            shutil.chown(password, self._user)
        password.chmod(0o600)
        subprocess.run(  # noqa: S603
            [
                *(tool("initdb"), "--username=harness", "--auth=scram-sha-256"),
                *(f"--pwfile={password}", "--encoding=UTF8", "--pgdata", data / "data"),
            ],
            user=self._user,
            cwd="/",
            check=True,
            capture_output=True,
            text=True,
        )
        config = self._folder / "redis.conf"  # not an argument, which everyone here can read
        config.touch(mode=0o600)
        config.write_text(
            f"bind 127.0.0.1\nport {self._ports['redis']}\ndir {self._folder}\nappendonly yes\n"
            f"requirepass {self._settings['REDIS_PASSWORD']}\nmaxmemory-policy noeviction\n"
        )

    def _how(self, service: str) -> tuple[list[str], dict[str, str], str | None]:
        """The command, its settings and its user, as compose.yaml has them."""
        if service == "postgres":
            command = [tool("postgres"), "-D", str(self._folder / "postgres" / "data")]
            command += ["-h", "127.0.0.1", "-p", str(self._ports["postgres"]), "-k", ""]
            return command, {}, self._user
        if service == "redis":
            return [tool("redis-server"), str(self._folder / "redis.conf")], {}, None
        app, keep = self._settings, self._folder
        env = {
            "DATABASE_URL": f"postgresql://harness_app:{app['APP_DB_PASSWORD']}"
            f"@127.0.0.1:{self._ports['postgres']}/harness",
            "REDIS_URL": f"redis://:{app['REDIS_PASSWORD']}@127.0.0.1:{self._ports['redis']}/0",
            "OPENQUANT_DATA_DIR": str(keep / "openquant"),
            "MONITORING_DB": str(keep / "monitoring.db"),
            "FORECAST_DIR": str(keep / "forecasts"),
            "RESEARCH_IN_API": "false",
            "AUTO_MIGRATE": "false",
            "DRILL_FEED_STOPPED": str(keep / "feed-stopped"),
            "DRILL_API_ADDRESS": f"127.0.0.1:{self.api_port}",
            **{variable: str(self._ports[name]) for name, variable in _PORTS.items()},
            **self._app_env,
        }
        if service == "api":
            env["CORE_URL"] = f"http://127.0.0.1:{self.core_port}"
        if self._stand_ins:
            command = [str(INSIDE / "stand_ins.py"), service]
        elif service == "api":
            command = ["-m", "harness_api", "--port", str(self.api_port), "--no-access-log"]
        else:
            command = ["-m", f"harness_api.{service}"]
        return [sys.executable, *command], env, None

    def _spawn(
        self, service: str, command: list[str], env: dict[str, str], user: str | None
    ) -> subprocess.Popen[bytes]:
        with (self._folder / f"{service}.log").open("ab") as log:
            return subprocess.Popen(  # noqa: S603 - our own commands
                command,
                env={"PATH": os.environ["PATH"], "HOME": str(self._folder), **env},
                cwd="/" if user else self._folder,  # so nothing reads the .env of the checkout
                user=user,
                stdout=log,
                stderr=log,
                start_new_session=True,  # Ctrl-C reaches the runner, which cleans up
            )

    def _run(self, service: str, spawn: Callable[[], subprocess.Popen[bytes]]) -> None:
        """Start it, and again whenever it ends by itself: ``restart: unless-stopped``."""
        with self._changing:
            self._spawns[service], self._running[service] = spawn, spawn()
        if self._watch is None:
            self._watch = threading.Thread(target=self._restart_ended)
            self._watch.start()

    def _restart_ended(self) -> None:
        while not self._closing.wait(1):
            with self._changing:
                for service, process in list(self._running.items()):
                    if process.poll() is not None:
                        self._running[service] = self._spawns[service]()

    def _alive(self, service: str) -> bool:
        return service in self._running and self._running[service].poll() is None

    def _signal(self, service: str, number: signal.Signals) -> None:
        with self._changing:
            for pid in _family(self._running[service].pid):
                with suppress(ProcessLookupError):
                    os.kill(pid, number)

    def _end(self, service: str, number: signal.Signals) -> None:
        """Ask the process, then remove what is left of its children."""
        with self._changing:
            process = self._running.pop(service)
            family = _family(process.pid)
            process.send_signal(number)
            try:
                process.wait(30)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(10)
            for pid in family[1:]:
                with suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)

    # --- stores ---------------------------------------------------------------------------------

    def _client(self, name: str, *arguments: str) -> str:
        return subprocess.run(  # noqa: S603
            [tool(name), *arguments], env=self._as_owner(), **_READ
        ).stdout

    def _as_owner(self) -> dict[str, str]:
        return {
            "PATH": f"{Path(tool('psql')).parent}:{os.environ['PATH']}",
            "PGHOST": "127.0.0.1",
            "PGPORT": str(self._ports["postgres"]),
            "PGUSER": "harness",
            "PGPASSWORD": self._settings["POSTGRES_PASSWORD"],
        }

    def _database(self) -> bool:
        """It answers, and has the roles that the Docker image makes on its first start."""
        there = "SELECT 1 FROM pg_database WHERE datname = 'harness'"
        if not self._client("psql", "-d", "postgres", "-tAc", there).strip():
            self._client("createdb", "harness")
        owner = {"POSTGRES_USER": "harness", "POSTGRES_DB": "harness", **self._as_owner()}
        names = ("APP_DB_PASSWORD", "MIGRATION_DB_PASSWORD", "MONITOR_DB_PASSWORD")
        roles = {name: self._settings[name] for name in names}
        command = ["/bin/sh", str(ROOT / "infra/postgres/roles.sh")]
        subprocess.run(command, env=owner | roles, **_READ)  # noqa: S603
        address = f"harness_migrate:{roles['MIGRATION_DB_PASSWORD']}@127.0.0.1"
        migrate = {
            "PATH": os.environ["PATH"],
            "DATABASE_URL": f"postgresql://{address}:{self._ports['postgres']}/harness",
        }
        subprocess.run(  # noqa: S603
            [sys.executable, "-m", "harness_api.migrations"],
            env=migrate,
            cwd=self._folder,
            **(_READ | {"timeout": 120}),
        )
        return True

    def _ready(self, service: str) -> bool:
        url = f"http://127.0.0.1:{self._ports[service]}/readyz"
        return httpx.get(url, timeout=5).is_success


_READ = {"check": True, "capture_output": True, "text": True, "timeout": 30}


def tool(name: str) -> str:
    """Debian keeps the PostgreSQL server outside PATH."""
    newest = sorted(Path("/usr/lib/postgresql").glob(f"*/bin/{name}"), key=_version)
    found = str(newest[-1]) if newest else shutil.which(name)
    if found is None:
        raise Failed(f"{name} is not installed, which --local needs")
    return found


def _version(path: Path) -> float:
    return float(path.parts[-3])


def _family(pid: int) -> list[int]:
    """The process and everything under it. PostgreSQL gives each child a group of its own."""
    listed = subprocess.run(["ps", "-Ao", "pid=,ppid="], **_READ).stdout  # noqa: S607
    children: dict[int, list[int]] = {}
    for line in listed.splitlines():
        child, parent = map(int, line.split())
        children.setdefault(parent, []).append(child)
    family = [pid]
    for member in family:  # grows while it runs
        family += children.get(member, [])
    return family


def _connects(port: int) -> bool:
    with suppress(OSError), socket.create_connection(("127.0.0.1", port), timeout=2):
        return True
    return False
