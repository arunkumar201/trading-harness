from __future__ import annotations

import os
import sys
from collections.abc import AsyncIterator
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
from harness_api.db import create_engine
from harness_api.services import Overrides
from harness_api.settings import Settings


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
