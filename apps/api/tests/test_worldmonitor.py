from __future__ import annotations

import asyncio
import copy
import time
from typing import Any

import pytest
import structlog
from api_support import PAYLOADS, FakeWorldMonitor
from harness.tools import Health, ToolRegistry, ToolUnavailable
from harness.tools.testing import assert_tool_contract
from harness_api.cache import MemoryCache
from harness_api.settings import Settings
from harness_api.worldmonitor.client import CircuitBreaker, CircuitOpen, McpClient, UpstreamError
from harness_api.worldmonitor.connector import EventsSnapshot, SnapshotCache, WorldMonitorConnector
from harness_api.worldmonitor.normalise import (
    clean_country,
    clean_text,
    clean_time,
    clean_url,
    news_events,
)


def make(fake: FakeWorldMonitor, **options: Any) -> McpClient:
    options = {"timeout": 1.0, "backoff": 0.001, **options}
    return McpClient("http://wm.test", "wm_key", transport=fake, **options)


@pytest.mark.parametrize("mode", ["json", "sse", "sse_open", "session"])
async def test_reply_formats(mode: str) -> None:
    fake = FakeWorldMonitor(mode)
    client = make(fake)
    async with asyncio.timeout(1):
        payload = await client.call_tool("get_market_data", {"limit": 5})
    assert payload["data"]["crypto"]["quotes"][0]["symbol"] == "BTC"
    call = fake.requests[-1]
    assert call["jsonrpc"] == "2.0" and call["method"] == "tools/call"
    assert call["params"] == {"name": "get_market_data", "arguments": {"limit": 5}}
    assert fake.headers[-1]["x-worldmonitor-key"] == "wm_key"
    assert fake.headers[-1]["accept"] == "application/json, text/event-stream"
    if mode == "session":
        methods = [r["method"] for r in fake.requests]
        expected = ["tools/call", "initialize", "notifications/initialized", "tools/call"]
        assert methods == expected
        await client.call_tool("get_market_data", {})
        assert len(fake.requests) == 5  # the session is kept
    await client.close()


@pytest.mark.parametrize(
    ("mode", "message"),
    [
        ("unauthorized", "refused the key"),
        ("tool_error", "could not answer"),
        ("garbage", "could not answer"),
        ("huge", "too large"),
        ("down", "can't be reached"),
        ("slow", "took too long"),
    ],
)
async def test_failures_are_plain_sentences(mode: str, message: str) -> None:
    client = make(FakeWorldMonitor(mode), timeout=0.1 if mode == "slow" else 2.0)
    with pytest.raises(UpstreamError, match=message) as caught:
        await client.call_tool("get_market_data", {})
    assert "secret detail" not in str(caught.value)


async def test_only_connection_errors_are_retried() -> None:
    down, refused = FakeWorldMonitor("down"), FakeWorldMonitor("unauthorized")
    for fake in (down, refused):
        with pytest.raises(UpstreamError):
            await make(fake, retries=2).call_tool("get_market_data", {})
    assert (down.attempts, refused.attempts) == (3, 1)


async def test_it_waits_5_seconds_and_retries_twice_unless_told_otherwise() -> None:
    fake = FakeWorldMonitor("down")
    client = McpClient("http://wm.test", None, transport=fake, backoff=0.001)
    with pytest.raises(UpstreamError):
        await client.call_tool("get_market_data", {})
    assert fake.attempts == 3
    assert Settings.model_fields["worldmonitor_timeout_seconds"].default == 5


async def test_breaker_opens_tests_once_and_closes() -> None:
    now = 0.0
    fake = FakeWorldMonitor("down")
    breaker = CircuitBreaker(failures=2, cooldown=30, clock=lambda: now)
    client = make(fake, retries=0, breaker=breaker)
    for _ in range(2):
        with pytest.raises(UpstreamError):
            await client.call_tool("get_market_data", {})
    with pytest.raises(CircuitOpen):
        await client.call_tool("get_market_data", {})
    assert fake.attempts == 2
    now = 31.0
    with pytest.raises(UpstreamError):  # the one test call fails, so it opens again
        await client.call_tool("get_market_data", {})
    with pytest.raises(CircuitOpen):
        await client.call_tool("get_market_data", {})
    assert fake.attempts == 3
    now = 62.0
    fake.mode, fake.delay = "json", 0.01
    results = await asyncio.gather(
        *(client.call_tool("get_market_data", {}) for _ in range(3)), return_exceptions=True
    )
    assert sum(isinstance(r, CircuitOpen) for r in results) == 2
    assert await client.call_tool("get_market_data", {})


async def test_a_cancelled_test_call_does_not_block_the_breaker() -> None:
    now = 0.0
    fake = FakeWorldMonitor("down")
    breaker = CircuitBreaker(failures=1, cooldown=1, clock=lambda: now)
    client = make(fake, retries=0, breaker=breaker)
    with pytest.raises(UpstreamError):
        await client.call_tool("get_market_data", {})
    now, fake.mode = 2.0, "slow"
    task = asyncio.create_task(client.call_tool("get_market_data", {}))
    await asyncio.sleep(0.01)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    fake.mode = "json"
    assert await client.call_tool("get_market_data", {})


def connector(fake: FakeWorldMonitor, **options: Any) -> WorldMonitorConnector:
    return WorldMonitorConnector(make(fake), MemoryCache(), **options)


async def test_events_are_normalised_and_cleaned() -> None:
    reading = await connector(FakeWorldMonitor()).events()
    assert reading.value is not None and reading.health is Health.OK
    events = reading.value.events
    assert len({e.id for e in events}) == len(events) == 4  # the India feed repeats the news
    oil = next(e for e in events if e.title.startswith("Oil"))
    assert oil.title == "Oil jumps as Red shipping slows & costs rise"
    assert (oil.category, oil.severity, oil.country) == ("economic", "high", "IN")
    assert oil.url == "https://news.example/oil"
    spam = next(e for e in events if e.source == "Spam")
    assert spam.url is None and spam.severity == "medium" and spam.category == "news"
    quake = next(e for e in events if e.category == "disaster")
    assert quake.title == "M6.7 earthquake: Andaman Islands, India" and quake.severity == "high"
    fight = next(e for e in events if e.category == "conflict")
    assert fight.country == "YE" and "7 reported deaths" in fight.title
    times = [e.occurred_at or "" for e in events]
    assert times == sorted(times, reverse=True)


async def test_tools() -> None:
    registry = ToolRegistry([connector(FakeWorldMonitor())])
    for tool in registry.tools():
        await assert_tool_contract(tool)
    found = await registry.run("get_world_events", {"country": "in", "text": "oil"})
    assert len(found.data["events"]) == 1 and found.source == "WorldMonitor"
    assert found.as_of == "2026-12-22T09:01:00+00:00" and found.synthetic is False
    quotes = await registry.run("get_world_market_data", {"asset_class": "commodity"})
    assert quotes.data["quotes"] == [
        {
            "symbol": "GC=F",
            "name": "Gold",
            "asset_class": "commodity",
            "price": 4200.5,
            "change_pct": 0.4,
        }
    ]
    assert quotes.data["sentiment"] == {"score": 41.0, "label": "Fear"}
    with pytest.raises(ToolUnavailable, match="Whoever runs this server can turn it on"):
        await WorldMonitorConnector(None, MemoryCache())._world_market(
            next(iter(registry.tools()[1:])).input_model()
        )


def stories(*categories: Any) -> dict[str, Any]:
    rows = [{"primaryTitle": f"Story {n}", "category": c} for n, c in enumerate(categories)]
    return {"data": {"insights": {"topStories": rows}}}


def categories_of(payload: dict[str, Any], unknown: dict[str, str] | None = None) -> list[str]:
    return [event.category for event in news_events(payload, unknown) if event is not None]


def test_every_documented_category_is_known() -> None:
    # The 14 in WorldMonitor's documentation, at the commit scripts/worldmonitor.sh pins.
    violence = ("conflict", "protest", "terrorism", "military", "crime", "cyber")
    society = ("diplomatic", "economic", "health", "tech", "general")
    places = ("disaster", "environmental", "infrastructure")
    unknown: dict[str, str] = {}
    assert "other" not in categories_of(stories(*violence, *society, *places), unknown)
    assert unknown == {}


def test_a_new_category_becomes_other_and_a_missing_one_stays_news() -> None:
    unknown: dict[str, str] = {}
    payload = stories("Space\u202eweather", "CYBER", None, "", 7, "x" * 99)
    payload["data"]["insights"]["topStories"].append({"category": "no-title"})
    expected = ["other", "cyber", "news", "news", "other", "other"]
    assert categories_of(payload, unknown) == expected
    assert list(unknown.values()) == ["space weather", "7", "x" * 39 + "…"]


async def test_unknown_categories_are_counted_once_per_story(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    news = copy.deepcopy(PAYLOADS["get_news_intelligence"])
    rows = news["data"]["insights"]["topStories"]
    rows[0]["category"] = "space"
    monkeypatch.setitem(PAYLOADS, "get_news_intelligence", news)
    wm = connector(FakeWorldMonitor())

    def count() -> float:
        return wm.unknown_categories.collect()[0].samples[0].value

    with structlog.testing.capture_logs() as lines:
        snapshot = await wm._fetch_events()  # the India feed repeats the same stories
        await wm._fetch_events()  # a later refresh still has them
    assert [e.category for e in snapshot.events if e.title.startswith("Oil")] == ["other"]
    assert count() == 1
    assert [(e["event"], e["categories"], e["count"]) for e in lines] == [
        ("worldmonitor_unknown_category", ["space"], 1)
    ]
    rows.append({"primaryTitle": "Another", "category": "space"})
    await wm._fetch_events()
    assert count() == 2


async def test_when_it_is_down_the_tool_says_so() -> None:
    registry = ToolRegistry([connector(FakeWorldMonitor("down"))])
    for name in ("get_world_events", "get_world_market_data"):
        with pytest.raises(ToolUnavailable, match=r"can't be reached|not answering"):
            await registry.run(name, {})


async def test_cached_then_stale_when_it_goes_down() -> None:
    fake = FakeWorldMonitor()
    wm = connector(fake, ttl=0.05)
    first = await wm.events()
    calls = fake.attempts
    await wm.events()
    assert fake.attempts == calls  # served from the cache
    fake.mode = "down"
    await asyncio.sleep(0.06)
    await wm.events()  # answers at once and refreshes behind the page
    await asyncio.sleep(0.1)
    after = await wm.events()
    assert after.health is Health.DEGRADED and "last copy" in after.detail
    assert after.value == first.value


async def test_a_slow_server_cannot_slow_the_page() -> None:
    wm = connector(FakeWorldMonitor("slow"), page_wait=0.05)
    started = time.perf_counter()
    reading = await wm.events()
    assert time.perf_counter() - started < 0.3
    assert reading.value is None and reading.health is Health.DOWN
    await wm.close()


async def test_one_missing_feed_is_reported() -> None:
    fake = FakeWorldMonitor()
    fake.failing = "get_conflict_events"
    reading = await connector(fake).events()
    assert reading.health is Health.DEGRADED and "conflicts" in reading.detail
    assert reading.value is not None and len(reading.value.events) == 3


async def test_concurrent_pages_share_one_refresh() -> None:
    calls = 0

    async def fetch() -> EventsSnapshot:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.01)
        return EventsSnapshot(events=[], as_of="now")

    cache = SnapshotCache("k", EventsSnapshot, fetch, MemoryCache(), ttl=60, page_wait=1)
    readings = await asyncio.gather(*(cache.get() for _ in range(20)))
    assert calls == 1 and all(r.health is Health.OK for r in readings)


def test_cleaning() -> None:
    assert (
        clean_text("&lt;script&gt;alert(1)&lt;/script&gt;hi\x00\u200b there") == "alert(1) hi there"
    )
    assert clean_text(None) == "" and len(clean_text("x" * 999)) == 240
    for bad in ("javascript:alert(1)", "data:text/html,x", "//x.example", "https://u:p@x.example"):
        assert clean_url(bad) is None
    assert clean_url('https://x.example/"onload=') is None and clean_url("https://[bad") is None
    assert clean_url("https://x.example/a?b=1") == "https://x.example/a?b=1"
    assert clean_time(0) is None and clean_time("soon") is None and clean_time(1e300) is None
    assert clean_time("2026-12-21T10:00:00Z") == "2026-12-21T10:00:00+00:00"
    assert clean_country("Atlantis") is None and clean_country("in") == "IN"
