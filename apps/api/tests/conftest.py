from __future__ import annotations

import os
import shutil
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

sys.path.insert(0, str(Path(__file__).parent))  # tests run in importlib mode

from api_support import PROVIDER, Client, Connect, make_provider
from harness.testing import SessionClock
from harness_api.app import create_app
from harness_api.db import create_engine, create_sessions, migrate
from harness_api.services import Overrides
from harness_api.settings import Settings
from harness_api.worker.queue import JobQueue
from job_support import MakeQueue


@pytest.fixture(autouse=True)
def _first_session() -> Any:
    yield
    PROVIDER.reset()


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)  # so a developer's own .env is not read
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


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
        "integration: needs PostgreSQL. Uses TEST_DATABASE_URL, or else a container of its own",
    )


# The same image as in compose.yaml.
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
    if started.returncode != 0:
        reason = f"no PostgreSQL: {(started.stderr.strip() or 'no output').splitlines()[-1]}"
        # CI has Docker, so there a skip would hide that nothing was tested.
        (pytest.fail if os.environ.get("CI") else pytest.skip)(reason)
    container = started.stdout.strip()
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


@pytest.fixture
def connect(database_url: str) -> Connect:
    """Starts the app with its lifespan. Call it twice to restart on the same database."""

    @asynccontextmanager
    async def start(
        model: BaseChatModel | None = None,
        worldmonitor: httpx.AsyncBaseTransport | None = None,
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
                worldmonitor_transport=worldmonitor,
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
