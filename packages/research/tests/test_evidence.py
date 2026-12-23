"""What each stored source keeps: when the app first had it, a hash of its text and a quote."""

from __future__ import annotations

import asyncio
import hashlib
import os
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from harness.connectors import MarketConnector
from harness.market import SyntheticProvider
from harness.tools import ToolRegistry, ToolResult
from harness_research import AnalystConnector, Reply, ResearchService, SampleNews, SqlRunStore
from harness_research.news import NewsFeed
from harness_research.store import metadata, runs
from harness_research.types import Report, Source
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

SYMBOL = "ZELQORA"
TODAY = date(2026, 12, 22)


class LongNews:
    """One headline far longer than a quote, holding a character PostgreSQL can't store."""

    title = "Zelqora Systems\0 wins an order " + "worth ₹1,234 " * 40

    async def latest(self) -> NewsFeed:
        feed = await SampleNews(today=TODAY).latest()
        item = feed.items[0].model_copy(update={"title": self.title})
        return feed.model_copy(update={"items": [item]})


@pytest.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    """SQLite by default. Set TEST_DATABASE_URL to run these on PostgreSQL."""
    url = os.environ.get("TEST_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'research.db'}")
    made = create_async_engine(url)
    async with made.begin() as connection:
        await connection.run_sync(metadata.drop_all)
    await SqlRunStore(made).create_tables()
    yield made
    await made.dispose()


def desk(engine: AsyncEngine, **options: Any) -> tuple[ResearchService, ToolRegistry]:
    registry = ToolRegistry([MarketConnector(SyntheticProvider(end=date(2026, 12, 18)))])
    news = options.pop("news", None) or SampleNews(today=TODAY)
    model = options.pop("model", None)
    research = ResearchService(SqlRunStore(engine), registry.run, news, model, **options)
    registry.register(AnalystConnector(research, registry.run))
    return research, registry


async def report_of(research: ResearchService, run_id: str) -> Report:
    record = await research.store.get(run_id)
    assert record and record.report
    return record.report


async def test_every_stored_source_has_a_time_a_hash_and_a_quote(engine: AsyncEngine) -> None:
    before = datetime.now(UTC)
    research, registry = desk(engine)
    run, _ = await research.start(SYMBOL)
    assert await research.run_one("worker-1")
    report = await report_of(research, run.id)

    assert {s.id for s in report.sources} >= {"price-1", "market-1", "news-1"}
    for source in report.sources:
        assert before <= source.available_at <= report.created_at
        assert source.content_sha256 == hashlib.sha256(source.text.encode()).hexdigest()
        assert source.quote and source.quote in source.text and len(source.quote) <= 200

    shown = (await registry.run("get_research_report", {"run_id": run.id})).data["sources"]
    assert all(s["available_at"] and s["content_sha256"] and s["quote"] for s in shown)
    assert not any("text" in s for s in shown)


async def test_a_long_headline_is_quoted_up_to_a_whole_word(engine: AsyncEngine) -> None:
    research, _ = desk(engine, news=LongNews())
    run, _ = await research.start(SYMBOL)
    assert await research.run_one("worker-1")
    report = await report_of(research, run.id)
    news = next(s for s in report.sources if s.id == "news-1")
    assert news.quote in news.text and 150 < len(news.quote) <= 200
    assert news.quote.endswith((" worth", " ₹1,234"))
    assert not news.changed  # the store dropped the NUL, which is not a change


async def test_a_resumed_run_keeps_the_time_its_facts_first_came(engine: AsyncEngine) -> None:
    class Stuck:
        name = "stuck"
        asked = 0

        async def complete(self, system: str, prompt: str) -> Reply:
            self.asked += 1
            await asyncio.sleep(30)
            raise AssertionError("cancelled before this")

    model = Stuck()
    research, _ = desk(engine, model=model, lease_seconds=0.3)
    run, _ = await research.start(SYMBOL)
    worker = asyncio.create_task(research.run_one("worker-1"))
    async with asyncio.timeout(5):
        while model.asked < 3:  # noqa: ASYNC110 (the fake model has no event to wait on)
            await asyncio.sleep(0.02)
    worker.cancel()
    await asyncio.gather(worker, return_exceptions=True)
    await asyncio.sleep(0.4)  # the lease lapses

    resumed = datetime.now(UTC)
    second, _ = desk(engine)
    assert await second.run_one("worker-2")
    sources = (await report_of(second, run.id)).sources
    assert len(sources) >= 3 and all(s.available_at < resumed for s in sources)


async def test_a_source_changed_after_the_report_is_called_out(engine: AsyncEngine) -> None:
    research, registry = desk(engine)
    run, _ = await research.start(SYMBOL)
    assert await research.run_one("worker-1")

    async def read() -> ToolResult:
        return await registry.run("get_research_report", {"run_id": run.id})

    assert "changed after" not in (await read()).summary
    async with engine.begin() as connection:
        stored = (await connection.execute(select(runs.c.report))).scalar_one()
        next(s for s in stored["sources"] if s["id"] == "price-1")["text"] += " It doubled."
        await connection.execute(update(runs).values(report=stored))
    result = await read()
    assert "changed after it was read" in result.summary
    assert result.data["warnings"][0].endswith("cite them: price-1.")


def test_a_source_stored_before_this_can_still_be_read() -> None:
    old = {"id": "s1", "title": "T", "text": "x", "provider": "p"}
    source = Source.model_validate(old | {"fetched_at": "2026-12-22T00:00:00Z"})
    assert source.available_at == datetime(2026, 12, 22, tzinfo=UTC)
    assert (source.quote, source.content_sha256, source.changed) == ("", None, False)
