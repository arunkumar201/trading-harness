import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from harness.tools import Health, ToolError, ToolRegistry
from harness.tools.testing import assert_tool_contract
from harness_market import (
    BarEvent,
    BarStore,
    Flag,
    InstrumentId,
    LiveHub,
    LiveMarketConnector,
    MarketFeed,
    Quote,
    Tick,
    TimeBar,
    serve,
)
from harness_market.live import Closed
from harness_market.providers import ReplaySource, SampleSource, practice_clock
from harness_market.session import Phase
from market_support import INFY, TCS, at, tick


def quote(clock: str, value: int, instrument: InstrumentId = INFY) -> Quote:
    return Quote(instrument, Decimal(value), at(clock), at(clock), Phase.CONTINUOUS, "test", 1)


def closed_bar() -> BarEvent:
    one = Decimal(1)
    return BarEvent("closed", TimeBar(INFY, "1m", at("10:00:00"), one, one, one, one, 1, "test"))


async def test_snapshot_then_deltas_keep_only_the_newest_price() -> None:
    hub = LiveHub()
    hub.publish_quote(quote("10:00:00", 100))
    sub = hub.subscribe([INFY])
    first = await sub.get()
    assert (first["type"], first["seq"], first["quotes"][0]["price"]) == ("snapshot", 1, "100")
    hub.publish_quote(quote("10:00:01", 101))
    hub.publish_quote(quote("10:00:02", 102))
    hub.publish_quote(quote("10:00:02", 500, TCS))  # not subscribed
    delta = await sub.get()
    assert (delta["type"], delta["seq"]) == ("delta", 2)
    assert [q["price"] for q in delta["quotes"]] == ["102"]
    assert sub.dropped == 1


async def test_a_listener_that_falls_behind_on_bars_is_disconnected() -> None:
    hub = LiveHub(max_bar_events=2)
    sub = hub.subscribe()
    for _ in range(3):
        hub.publish_bar(closed_bar())
    with pytest.raises(Closed, match="too_slow"):
        await sub.get()
    assert (hub.subscribers, hub.slow_disconnects) == (0, 1)


async def test_serve_drops_a_client_that_does_not_read() -> None:
    hub = LiveHub()
    hub.publish_quote(quote("10:00:00", 100))

    async def stuck(_: str) -> None:
        await asyncio.sleep(10)

    assert await serve(hub.subscribe(), stuck, send_timeout=0.01) == "too_slow"
    assert hub.subscribers == 0


async def test_serve_sends_json() -> None:
    hub = LiveHub()
    hub.publish_quote(quote("10:00:00", 100))
    sub = hub.subscribe()
    sent: list[str] = []

    async def send(text: str) -> None:
        sent.append(text)
        sub.close("done")

    assert await serve(sub, send) == "done"
    assert json.loads(sent[0])["type"] == "snapshot"


class Flaky:
    """Fails once, then carries on a few minutes later."""

    name = "flaky"
    synthetic = False

    def __init__(self) -> None:
        self.calls = 0

    async def stream(self, instruments: Sequence[InstrumentId]) -> AsyncIterator[Tick]:
        self.calls += 1
        if self.calls == 1:
            yield tick("10:00:10", 100)
            raise ConnectionResetError
        yield tick("10:03:00", 101)
        await asyncio.sleep(10)


async def test_reconnect_flags_the_bars_around_the_lost_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_sleep = asyncio.sleep

    async def quick(delay: float) -> None:
        await real_sleep(min(delay, 0.001) if delay != 10 else delay)

    monkeypatch.setattr(asyncio, "sleep", quick)
    feed = MarketFeed(Flaky(), [INFY], clock=lambda: at("10:00:20"))
    task = asyncio.create_task(feed.run(tick_every=60))
    while feed.counts["accepted"] < 2:
        await real_sleep(0.001)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    bars = feed.builder.current(INFY)
    assert feed.counts["disconnects"] == 1
    assert Flag.GAP in bars[0].flags


async def test_prices_keep_streaming_when_the_store_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = BarStore(tmp_path, synthetic=False)
    feed = MarketFeed(ReplaySource([]), [INFY], store=store)

    def broken(_: object) -> int:
        raise OSError("disk full")

    monkeypatch.setattr(store, "write", broken)
    feed.on_tick(tick("10:00:00", 100))
    feed.on_tick(tick("10:01:05", 101))
    await feed.write_pending()
    assert feed.recording is False and feed.hub.latest[INFY].price == Decimal(101)
    monkeypatch.undo()
    await feed.write_pending()
    assert feed.recording is True and len(store.read("1m")) == 1


def test_stale_means_old_during_market_hours() -> None:
    now: list[datetime] = [at("10:00:00")]
    feed = MarketFeed(ReplaySource([]), [INFY], clock=lambda: now[0])
    assert feed.is_stale(INFY)
    for second in range(45, 60):  # a busy stock: a price every second
        feed.on_tick(tick(f"09:59:{second}", 100))
    feed.on_tick(tick("10:00:00", 100))
    assert not feed.is_stale(INFY)
    now[0] += timedelta(seconds=16)
    assert feed.is_stale(INFY)
    # A last trade from just before the close is still good in the evening.
    feed.on_tick(tick("15:29:50", 100))
    now[0] = at("18:00:00")
    assert not feed.is_stale(INFY)


def test_sample_and_real_prices_never_share_a_store(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="different stores"):
        MarketFeed(SampleSource(), [], store=BarStore(tmp_path, synthetic=False))


async def test_chat_tools_report_stale_and_sample() -> None:
    feed = MarketFeed(ReplaySource([]), [INFY], clock=lambda: at("10:05:00"))
    registry = ToolRegistry()
    connector = LiveMarketConnector(feed)
    registry.register(connector)
    assert (await connector.status())[0] is Health.DEGRADED
    with pytest.raises(ToolError, match="No live price"):
        await registry.run("get_live_quote", {"symbol": "INFY"})
    feed.on_tick(tick("10:00:00", 100))
    result = await registry.run("get_live_quote", {"symbol": "infy"})
    assert result.data["stale"] is True and "stale" in result.summary
    bars = await registry.run("get_intraday_bars", {"symbol": "INFY"})
    assert bars.data["bars"][0]["close"] == "100.0000"
    for tool in registry.tools():
        await assert_tool_contract(tool, {"symbol": "INFY"})


def test_sample_prices_move_even_when_the_market_is_shut() -> None:
    evening = [at("20:00:00")]
    clock = practice_clock(lambda: evening[0])
    assert clock() == at("10:00:00")
    evening[0] += timedelta(seconds=5)
    assert clock() == at("10:00:05")
    open_hours = practice_clock(lambda: at("11:00:00"))
    assert open_hours() == at("11:00:00")
