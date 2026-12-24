from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from langchain_core.language_models import BaseChatModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

sys.path.insert(0, str(Path(__file__).parent))  # tests run in importlib mode

from api_support import PROVIDER, Client, Connect, make_provider
from core_support import PERSON, ReplayedCore, empty
from harness.testing import SessionClock
from harness_api.app import create_app
from harness_api.context import Caller, set_caller
from harness_api.db import create_engine, create_sessions, migrate
from harness_api.integrations.catalogue import catalogue
from harness_api.services import Overrides
from harness_api.settings import Settings
from harness_api.worker.queue import JobQueue
from harness_monitoring.notify.email import SmtpSend
from job_support import MakeQueue


@pytest.fixture(autouse=True)
def _first_session() -> Any:
    yield
    PROVIDER.reset()


@pytest.fixture(autouse=True)
def _nobody_asked() -> None:
    set_caller(Caller())  # a test that acts as a person must not leave that to the next one


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)  # so a developer's own .env is not read
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    for name in [n for n in os.environ if n.startswith("HARNESS_NOTIFY_")]:
        monkeypatch.delenv(name)
    for name in (value.name for spec in catalogue().values() for value in spec.env):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENQUANT_DATA_DIR", str(tmp_path / "openquant"))  # nor their data


@pytest.fixture
async def database_url(tmp_path: Path) -> str:
    """SQLite by default. Set TEST_DATABASE_URL to run everything on Postgres."""
    url = os.environ.get("TEST_DATABASE_URL")
    if url is None:
        return f"sqlite+aiosqlite:///{tmp_path / 'data' / 'test.db'}"
    engine = create_engine(url)
    async with engine.begin() as connection:
        await connection.execute(text("DROP SCHEMA public CASCADE"))
        await connection.execute(text("CREATE SCHEMA public"))
    await engine.dispose()
    return url


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "integration: needs PostgreSQL or Redis. Starts them in Docker, or uses TEST_DATABASE_URL",
    )


# The same images as in compose.yaml.
_REDIS = (
    "valkey/valkey:8.1.13-alpine"
    "@sha256:082126f460d612af52b7266ca1b20e870a2f03487c680fabd1d6c053f6d2d6b1"
)
_POSTGRES = (
    "postgres:18-alpine@sha256:8b91ad9fee480dd9c050dd82285299bd6922db2a7cf19afb00fdb936ec561ce5"
)


@pytest.fixture(scope="session")
def postgres_server() -> Iterator[str]:
    """The address of a PostgreSQL that these tests may empty, signed in as its superuser."""
    if url := os.environ.get("TEST_DATABASE_URL"):
        if not url.startswith("postgresql"):
            pytest.skip("TEST_DATABASE_URL is not a PostgreSQL database")
        yield url
        return
    started = _docker(
        *("run", "--detach", "--rm", "--publish", "127.0.0.1::5432"),
        *("--env", "POSTGRES_HOST_AUTH_METHOD=trust", _POSTGRES),
    )
    container = _container("PostgreSQL", started)
    try:
        # Over TCP: while the image sets itself up, PostgreSQL answers on its socket only.
        ready = ("exec", container, "pg_isready", "--host", "127.0.0.1", "--username", "postgres")
        deadline = time.monotonic() + 60
        while _docker(*ready).returncode != 0:
            assert time.monotonic() < deadline, _docker("logs", container).stderr
            time.sleep(0.2)
        port = _docker("port", container, "5432/tcp").stdout.strip().rpartition(":")[2]
        yield f"postgresql+asyncpg://postgres@127.0.0.1:{port}/postgres"
    finally:
        _docker("rm", "--force", "--volumes", container)


class RedisServer:
    """A Valkey that keeps its data and its address when it restarts, as the one in Compose does."""

    def __init__(self) -> None:
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        self.url = f"redis://127.0.0.1:{port}/0"
        started = _docker(
            *("run", "--detach", "--publish", f"127.0.0.1:{port}:6379", _REDIS),
            *("valkey-server", "--appendonly", "yes", "--maxmemory-policy", "noeviction"),
        )
        self._container = _container("Valkey", started)

    def command(self, *arguments: str) -> str:
        return _docker("exec", self._container, "valkey-cli", *arguments).stdout.strip()

    def stop(self) -> None:
        assert _docker("stop", self._container).returncode == 0

    def start(self) -> None:
        assert _docker("start", self._container).returncode == 0

    def wait(self) -> None:
        deadline = time.monotonic() + 60
        while self.command("ping") != "PONG":
            assert time.monotonic() < deadline, _docker("logs", self._container).stdout
            time.sleep(0.1)

    def remove(self) -> None:
        _docker("rm", "--force", "--volumes", self._container)


class LocalRedis(RedisServer):
    """The same from the Valkey or Redis of this machine, whatever its version."""

    def __init__(self, folder: Path, name: str) -> None:
        self._name = name
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            self._port = str(free.getsockname()[1])
        self.url = f"redis://127.0.0.1:{self._port}/0"
        self._folder = folder
        self._process: subprocess.Popen[bytes] | None = None
        self.start()

    def command(self, *arguments: str) -> str:
        return subprocess.run(  # noqa: S603 - fixed commands
            [f"{self._name}-cli", "-p", self._port, *arguments],
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout.strip()

    def stop(self) -> None:
        assert self._process is not None
        self._process.terminate()
        self._process.wait(30)

    def start(self) -> None:
        self._process = subprocess.Popen(  # noqa: S603 - fixed command
            [
                *(f"{self._name}-server", "--port", self._port, "--bind", "127.0.0.1"),
                *("--appendonly", "yes", "--maxmemory-policy", "noeviction"),
                *("--dir", str(self._folder)),
            ],
            stdout=subprocess.DEVNULL,
        )

    def remove(self) -> None:
        self.stop()


class PostgresServer:
    """A PostgreSQL of its own, for a test that stops it. It keeps its data and its address."""

    def __init__(self) -> None:
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        self.url = f"postgresql+asyncpg://postgres@127.0.0.1:{port}/postgres"
        started = _docker(
            *("run", "--detach", "--publish", f"127.0.0.1:{port}:5432"),
            *("--env", "POSTGRES_HOST_AUTH_METHOD=trust", _POSTGRES),
        )
        self._container = _container("PostgreSQL", started)

    def stop(self) -> None:
        assert _docker("stop", self._container).returncode == 0

    def start(self) -> None:
        assert _docker("start", self._container).returncode == 0

    def wait(self) -> None:
        ready = ("pg_isready", "--host", "127.0.0.1", "--username", "postgres")
        deadline = time.monotonic() + 60
        while _docker("exec", self._container, *ready).returncode != 0:
            assert time.monotonic() < deadline, _docker("logs", self._container).stderr
            time.sleep(0.2)

    def remove(self) -> None:
        _docker("rm", "--force", "--volumes", self._container)


@pytest.fixture
def own_postgres() -> Iterator[PostgresServer]:
    server = PostgresServer()
    try:
        server.wait()
        yield server
    finally:
        server.remove()


def _programs(name: str) -> tuple[str, str]:
    return f"{name}-server", f"{name}-cli"


@pytest.fixture(scope="session")
def _redis(tmp_path_factory: pytest.TempPathFactory) -> Iterator[RedisServer]:
    no_docker = _docker("info").returncode != 0 and not os.environ.get("CI")
    here = [name for name in ("valkey", "redis") if all(map(shutil.which, _programs(name)))]
    if no_docker and here:
        server: RedisServer = LocalRedis(tmp_path_factory.mktemp("redis"), here[0])
    else:
        server = RedisServer()
    try:
        server.wait()
        yield server
    finally:
        server.remove()


@pytest.fixture
def redis_server(_redis: RedisServer) -> RedisServer:
    """A running, empty Valkey: that of compose.yaml, or without Docker the one of this machine."""
    _redis.command("flushall")
    return _redis


def _container(what: str, started: subprocess.CompletedProcess[str]) -> str:
    if started.returncode != 0:
        reason = f"no {what}: {(started.stderr.strip() or 'no output').splitlines()[-1]}"
        # CI has Docker, so there a skip would hide that nothing was tested.
        (pytest.fail if os.environ.get("CI") else pytest.skip)(reason)
    return started.stdout.strip()


def _docker(*arguments: str) -> subprocess.CompletedProcess[str]:
    docker = shutil.which("docker")
    if docker is None:
        return subprocess.CompletedProcess(arguments, 1, "", "Docker is not installed")
    return subprocess.run(  # noqa: S603 - fixed commands
        [docker, *arguments], capture_output=True, text=True, timeout=300
    )


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.integration)])
async def jobs_url(request: pytest.FixtureRequest, tmp_path: Path) -> str:
    if request.param == "sqlite":
        address = f"sqlite+aiosqlite:///{tmp_path / 'jobs.db'}"
    else:
        address = request.getfixturevalue("postgres_server")
    engine = create_engine(address)
    if request.param == "postgres":
        async with engine.begin() as connection:
            await connection.execute(text("DROP SCHEMA public CASCADE"))
            await connection.execute(text("CREATE SCHEMA public"))
    await migrate(engine)
    await engine.dispose()
    return address


@pytest.fixture
async def make_queue(jobs_url: str) -> AsyncIterator[MakeQueue]:
    """Each call is another worker, with connections of its own."""
    engines = []

    def make(**options: object) -> JobQueue:
        engines.append(create_engine(jobs_url))
        return JobQueue(create_sessions(engines[-1]), **options)  # type: ignore[arg-type]

    yield make
    for engine in engines:
        await engine.dispose()


def no_mail(*_: Any) -> None:
    raise AssertionError("this test sends no e-mail")


@pytest.fixture
def connect(database_url: str) -> Connect:
    """Starts the app with its lifespan. Call it twice to restart on the same database."""

    @asynccontextmanager
    async def start(
        model: BaseChatModel | None = None,
        worldmonitor: httpx.AsyncBaseTransport | None = None,
        core: httpx.AsyncBaseTransport | None = None,
        company: httpx.AsyncBaseTransport | None = None,
        mail: SmtpSend = no_mail,
        **settings: Any,
    ) -> AsyncIterator[Client]:
        if worldmonitor is not None:
            settings.setdefault("worldmonitor_url", "http://worldmonitor.test")
        settings.setdefault("live_sample_ticks_per_second", 0)  # a test that wants it asks
        app = create_app(
            Settings(database_url=database_url, **settings),
            Overrides(
                provider=PROVIDER,
                provider_factory=make_provider,
                clock=SessionClock(PROVIDER),
                chat_model=model,
                transports={"worldmonitor": worldmonitor} if worldmonitor else {},
                core_transport=core,
                company_transport=company,
                send_mail=mail,
                warm_up=False,
            ),
        )
        async with (
            app.router.lifespan_context(app),
            Client(transport=httpx.ASGITransport(app), base_url="http://localhost") as client,
        ):
            client.services = app.state.services
            yield client

    return start


@pytest.fixture
async def client(connect: Connect) -> AsyncIterator[Client]:
    async with connect() as started:
        yield started


@pytest.fixture
async def engine(postgres_server: str) -> AsyncIterator[AsyncEngine]:
    """An empty database on PostgreSQL, with its tables."""
    engine = await empty(postgres_server)
    yield engine
    await engine.dispose()


@pytest.fixture
def replayed(tmp_path: Path) -> Iterator[Any]:
    """Makes a ``ReplayedCore`` for a database, and ends its process after the test."""
    set_caller(PERSON)
    started: list[ReplayedCore] = []

    def make(url: str, redis_url: str = "") -> ReplayedCore:
        started.append(ReplayedCore(url, tmp_path, redis_url))
        return started[-1]

    yield make
    for core in started:
        core.end()
