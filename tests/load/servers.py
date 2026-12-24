"""Starts what one run needs on this machine, and stops all of it again.

Its own PostgreSQL, Redis, folder and ports, so it can't touch an app that is already running.
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx

HERE = Path(__file__).resolve().parent
PARTS = ("market", "core", "api", "callers")


class Failed(Exception):
    """The run could not be made. The text says why."""


def find(program: str) -> str:
    """Debian keeps PostgreSQL's programs outside the PATH."""
    others = sorted(Path("/usr/lib/postgresql").glob(f"*/bin/{program}"))
    found = shutil.which(program) or (str(others[-1]) if others else None)
    if found is None:
        raise Failed(f"{program} is not installed. The load test needs PostgreSQL and Redis.")
    return found


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class Servers:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._running: dict[str, subprocess.Popen[bytes]] = {}

    def start(self, name: str, command: list[str], user: str | None = None, **env: str) -> None:
        """Only the settings given here: a key or an address in the shell never gets in."""
        with (self.folder / f"{name}.log").open("wb") as log:
            self._running[name] = subprocess.Popen(  # noqa: S603 - our own programs
                command,
                cwd=self.folder,
                env={"PATH": os.environ["PATH"], "HOME": str(self.folder), **env},
                stdout=log,
                stderr=subprocess.STDOUT,
                user=user,
                start_new_session=True,  # so that its own child processes can be stopped too
            )

    def wait(self, name: str, ready: Callable[[], object], seconds: float = 90) -> None:
        deadline = time.monotonic() + seconds
        while True:
            self.check()
            with contextlib.suppress(httpx.HTTPError, OSError):
                if ready():
                    return
            if time.monotonic() > deadline:
                raise Failed(f"{name} was not ready after {seconds:g} seconds.{self._end(name)}")
            time.sleep(0.05)

    def cpu_seconds(self, prefix: str) -> float:
        """The processor time of the programs whose name starts with this, on Linux."""
        spent = 0
        for name, process in self._running.items():
            if name.startswith(prefix):
                fields = Path(f"/proc/{process.pid}/stat").read_text().rpartition(")")[2].split()
                spent += int(fields[11]) + int(fields[12])  # utime and stime
        return spent / os.sysconf("SC_CLK_TCK")

    def check(self) -> None:
        for name, process in self._running.items():
            if process.poll() is not None:
                raise Failed(f"{name} ended by itself.{self._end(name)}")

    def _end(self, name: str) -> str:
        text = (self.folder / f"{name}.log").read_text(errors="replace")
        return f" Its last lines:\n{text[-3000:]}"

    def signal(self, number: signal.Signals) -> None:
        for name in PARTS:
            self._running[name].send_signal(number)

    def stop(self) -> None:
        for name, process in reversed(self._running.items()):
            # SIGINT is PostgreSQL's fast stop. SIGTERM would wait for every connection.
            process.send_signal(signal.SIGINT if name == "postgres" else signal.SIGTERM)
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(20)
            with contextlib.suppress(ProcessLookupError):  # also what it left behind
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()


def _connects(port: int) -> bool:
    with socket.create_connection(("127.0.0.1", port), timeout=1):
        return True


def start_postgres(servers: Servers) -> int:
    """An empty PostgreSQL in the folder of this run. Returns its port."""
    folder, database = servers.folder, free_port()
    data = folder / "postgres"
    data.mkdir()
    user = None
    if os.geteuid() == 0:  # PostgreSQL refuses to run as root
        user = "postgres"
        folder.chmod(0o711)
        shutil.chown(data, user)
    subprocess.run(  # noqa: S603 - our own program
        [find("initdb"), "--pgdata", str(data / "data"), "--username=load", "--auth=trust"],
        check=True,
        capture_output=True,
        cwd=data,
        user=user,
    )
    options = {"port": database, "listen_addresses": "127.0.0.1", "unix_socket_directories": data}
    servers.start(
        "postgres",
        [find("postgres"), "-D", str(data / "data")]
        + [part for name, value in options.items() for part in ("-c", f"{name}={value}")],
        user,
    )
    servers.wait("postgres", lambda: _connects(database))
    return database


def start_stores(servers: Servers) -> dict[str, str]:
    """An empty PostgreSQL and Redis. Returns the settings that point the app at them."""
    redis = free_port()
    servers.start(
        "redis",
        [find("redis-server"), "--port", str(redis), "--bind", "127.0.0.1", "--save", ""],
    )
    database = start_postgres(servers)
    servers.wait("redis", lambda: _connects(redis))
    return {
        "DATABASE_URL": f"postgresql://load@127.0.0.1:{database}/postgres",
        "REDIS_URL": f"redis://127.0.0.1:{redis}/0",
    }


def _start(servers: Servers, setup: dict[str, Any]) -> None:
    folder, python = servers.folder, sys.executable
    market, core = free_port(), free_port()
    env = {
        "SETUP": json.dumps(setup),
        **start_stores(servers),
        "CORE_SECRET": secrets.token_hex(32),
        "HARNESS_API_TOKEN": secrets.token_hex(24),
        "MARKET_PORT": str(market),
        "CORE_PORT": str(core),
    }
    # The API sends orders to core. Each part is ready before the next one needs it.
    for name, port in (("core", core), ("market", market), ("api", setup["api_port"])):
        more = {"CORE_URL": f"http://127.0.0.1:{core}"} if name == "api" else {}
        servers.start(name, [python, str(HERE / "parts.py"), name], **env, **more)
        url = f"http://127.0.0.1:{port}/readyz"
        servers.wait(
            name, lambda url=url: httpx.get(url, timeout=5, trust_env=False).status_code == 200
        )
    servers.start("callers", [python, str(HERE / "parts.py"), "callers"], **env)
    servers.wait("callers", (folder / "callers.ready").exists)


@contextlib.contextmanager
def started(setup: dict[str, Any]) -> Iterator[Servers]:
    """The whole app under load, until the block ends."""
    with tempfile.TemporaryDirectory(prefix="load-") as name:
        servers = Servers(Path(name))
        try:
            _start(servers, {**setup, "api_port": free_port()})
            yield servers
        finally:
            servers.stop()
