"""Live prices from the market process to a reader in another one, over a real Redis."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from api_support import PROVIDER, Client, Connect, until
from harness.sample import RECORDED_DAY
from harness.tools import Health
from harness_api.app import create_app
from harness_api.integrations.catalogue import catalogue
from harness_api.integrations.spec import AnySpec, EnvValue, IntegrationSpec, NoSettings
from harness_api.market.__main__ import Feeds, stream_prices, work
from harness_api.market.channel import QuoteReader, QuoteSender, connect
from harness_api.runtime import Process
from harness_api.services import Overrides
from harness_api.settings import Settings
from harness_market import (
    BarStore,
    InstrumentId,
    LiveHub,
    MarketFeed,
    Quality,
    Quote,
    Tick,
    TimeBar,
)
from harness_market.providers import ReplaySource
from harness_market.session import IST, Phase
from prometheus_client import REGISTRY

SYMBOL = "ZELQORA"
ONE, TWO = InstrumentId("NSE:ONE"), InstrumentId("NSE:TWO")


class RedisServer:
    """Keeps its address when it restarts, but not its data."""

    def __init__(self, program: str, folder: Path) -> None:
        self._program, self._folder = program, folder
        self._socket = folder / "r.sock"
        self.url = f"unix://{self._socket}"

    async def start(self) -> None:
        self._process = await asyncio.create_subprocess_exec(
            self._program, "--port", "0", "--unixsocket", str(self._socket),
            "--save", "", "--dir", str(self._folder), stdout=asyncio.subprocess.DEVNULL,
        )  # fmt: skip

        async def listening() -> bool:
            return self._socket.exists()

        await until(listening)

    async def stop(self) -> None:
        if self._process.returncode is None:
            self._process.terminate()
        await self._process.wait()
        self._socket.unlink(missing_ok=True)


@pytest.fixture
async def redis_server(tmp_path: Path) -> AsyncIterator[RedisServer]:
    program = shutil.which("redis-server")
    if program is None:
        # In CI a skip would hide that nothing was tested.
        (pytest.fail if os.environ.get("CI") else pytest.skip)("redis-server is not installed")
    server = RedisServer(program, tmp_path)
    await server.start()
    yield server
    await server.stop()


@asynccontextmanager
async def reading(url: str) -> AsyncIterator[QuoteReader]:
    reader = QuoteReader(connect(url))
    task = asyncio.create_task(reader.run())
    try:
        yield reader
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@asynccontextmanager
async def streaming(feed: MarketFeed, url: str) -> AsyncIterator[Process]:
    process, redis = Process(Settings()), connect(url)
    task = asyncio.create_task(stream_prices(process, feed, redis))
    try:
        yield process
        assert not task.done()  # it never had to be started again
    finally:
        process.stop.set()
        await asyncio.wait_for(task, 5)
        await redis.aclose()


def quote(instrument: InstrumentId, price: int, seq: int) -> Quote:
    now = datetime.now(UTC)
    return Quote(instrument, Decimal(price), now, now, Phase.CONTINUOUS, "test", 1, seq=seq)


class Provider:
    """A price every 50 ms, until it is told to go down."""

    name = "test"
    synthetic = True
    who = ONE

    def __init__(self) -> None:
        self.started = datetime.now(UTC)
        self.up = True
        self.sent = self.subscribed = 0

    def clock(self) -> datetime:
        """Always during trading hours, whenever the test runs."""
        return datetime(2026, 12, 21, 10, 0, tzinfo=IST) + (datetime.now(UTC) - self.started)

    async def stream(self, instruments: Sequence[InstrumentId]) -> AsyncIterator[Tick]:
        if self.up:
            self.subscribed += 1
        while True:
            if not self.up:
                raise ConnectionRefusedError
            self.sent += 1
            now, price = self.clock(), Decimal(100 + self.sent % 7)
            yield Tick(self.who, price, 1, now, now, self.name, self.sent, synthetic=self.synthetic)
            await asyncio.sleep(0.05)


async def test_a_provider_that_is_down_for_ten_seconds_comes_back(
    redis_server: RedisServer,
) -> None:
    provider = Provider()
    feed = MarketFeed(provider, [ONE], clock=provider.clock)
    async with streaming(feed, redis_server.url) as process, reading(redis_server.url) as reader:

        async def ready() -> bool:
            return await process.is_ready() and ONE in reader.hub.latest

        await until(ready)
        provider.up = False

        async def down() -> bool:
            return not await process.is_ready()

        await until(down)
        await asyncio.sleep(10)
        before = reader.hub.latest[ONE]
        assert reader.current  # the market process is there, only the provider is not
        provider.up = True

        async def newer() -> bool:
            return reader.hub.latest[ONE].seq > before.seq and await process.is_ready()

        await until(newer, 20)
    after = reader.hub.latest[ONE]
    assert provider.subscribed == 2
    assert after.exchange_ts - before.exchange_ts > timedelta(seconds=10)
    assert after.received_ts >= after.exchange_ts and after.quality is Quality.SIMULATED


async def test_a_recorded_day_ends_with_the_same_prices_in_both_processes(
    redis_server: RedisServer,
) -> None:
    source = ReplaySource(RECORDED_DAY)
    last = source.ticks[-1].received_ts
    feed = MarketFeed(source, sorted({t.instrument for t in source.ticks}), clock=lambda: last)
    async with reading(redis_server.url) as reader:
        redis = connect(redis_server.url)
        sender = asyncio.create_task(QuoteSender(feed.hub, redis, feed.clock).run())
        await feed.run(reconnect=False)

        async def same() -> bool:
            return reader.hub.latest == feed.hub.latest

        await until(same)
        assert len(reader.hub.latest) == 8
        assert abs(reader.clock() - last) < timedelta(seconds=10)
        sender.cancel()
        await asyncio.gather(sender, return_exceptions=True)
        await redis.aclose()


async def test_only_the_newest_price_waits_while_redis_is_away(
    redis_server: RedisServer,
) -> None:
    def dropped() -> float:
        return REGISTRY.get_sample_value("quotes_dropped_total") or 0

    hub, redis = LiveHub(), connect(redis_server.url)
    hub.publish_quote(quote(TWO, 5, 1))
    sender = QuoteSender(hub, redis, lambda: datetime.now(UTC))
    task = asyncio.create_task(sender.run())
    async with reading(redis_server.url) as reader:

        async def heard() -> bool:
            return TWO in reader.hub.latest

        await until(heard)
        await redis_server.stop()
        before = dropped()
        for seq in range(1, 501):
            hub.publish_quote(quote(ONE, seq, seq))
        await asyncio.sleep(0.2)
        assert not sender.connected
        await redis_server.start()

        async def newest() -> bool:
            known = reader.hub.latest.get(ONE)
            return known is not None and known.price == 500

        await until(newest, 20)
        assert dropped() - before == 499
        assert sender.connected and reader.current
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await redis.aclose()


async def test_a_reader_that_starts_late_gets_quiet_stocks_too(redis_server: RedisServer) -> None:
    hub, redis = LiveHub(), connect(redis_server.url)
    task = asyncio.create_task(QuoteSender(hub, redis, lambda: datetime.now(UTC)).run())
    only = quote(TWO, 5, 1)
    hub.publish_quote(only)
    await asyncio.sleep(0.5)
    async with reading(redis_server.url) as reader:

        async def heard() -> bool:
            return reader.hub.latest == {TWO: only}

        await until(heard)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await redis.aclose()


def message(sender: QuoteSender, *quotes: Quote) -> str:
    return sender._message(quotes)


async def test_the_reader_keeps_the_newest_and_starts_over_with_a_new_sender() -> None:
    redis = connect("redis://127.0.0.1:1/0")  # never called
    first = QuoteSender(LiveHub(), redis, lambda: datetime.now(UTC))
    reader = QuoteReader(redis)
    assert not reader.current
    listening = reader.hub.subscribe()
    newest = quote(ONE, 102, 2)
    reader.receive(message(first, newest, quote(TWO, 5, 1)))
    reader.receive(message(first, quote(ONE, 101, 1)))
    reader.receive(message(first, newest))  # the table again: nobody is told twice
    assert reader.hub.latest[ONE] == newest and reader.current
    assert listening.dropped == 0
    for broken in (
        b"{",
        b"[]",
        b'{"run":"x","ahead":0,"quotes":[{"instrument":"NSE:ONE"}]}',
        b'{"run":"x","ahead":1e300,"quotes":[]}',
        b'{"run":"x","ahead":8e13,"quotes":[]}',
    ):
        reader.receive(broken)
    assert reader.hub.latest[ONE] == newest

    # A sample market that starts again may go back in time.
    earlier = timedelta(hours=-2)
    second = QuoteSender(LiveHub(), redis, lambda: datetime.now(UTC) + earlier)
    restarted = replace(newest, exchange_ts=newest.exchange_ts + earlier, seq=1)
    reader.receive(message(second, restarted))
    assert reader.hub.latest == {ONE: restarted}
    assert abs(reader.clock() - datetime.now(UTC) - earlier) < timedelta(seconds=1)


async def test_the_api_shows_the_prices_of_the_market_process(
    connect: Connect, redis_server: RedisServer
) -> None:
    settings = Settings(redis_url=redis_server.url, live_sample_ticks_per_second=2000)
    process = Process(settings)
    market = asyncio.create_task(work(process))
    try:
        async with connect(redis_url=redis_server.url, live_sample_ticks_per_second=2000) as client:
            stream = client.services.analysis.updates([f"NSE:{SYMBOL}"])
            async with asyncio.timeout(30):
                async for update in stream:
                    if any(v.status == "live" and v.synthetic for v in update.analyses):
                        break
            await stream.aclose()
            market_url = "/api/v1/market"
            batch = (await client.get(f"{market_url}/quotes?symbols={SYMBOL}")).json()
            assert batch["quotes"][0]["quality"] == "simulated" and batch["meta"]["synthetic"]
            series = (await client.get(f"{market_url}/bars/{SYMBOL}?interval=1m")).json()
            assert series["bars"] and series["meta"]["synthetic"]
    finally:
        process.stop.set()
        await asyncio.wait_for(market, 10)


def test_a_table_is_read_only_where_it_is_new(monkeypatch: pytest.MonkeyPatch) -> None:
    def table(run: str, *quotes: Quote) -> str:
        rows = [one.as_json() for one in quotes]
        return json.dumps({"run": run, "ahead": 0, "stale": [], "quotes": rows})

    read: list[str] = []
    from_json = Quote.from_json

    def noted(row: dict[str, Any]) -> Quote:
        read.append(row["instrument"])
        return from_json(row)

    monkeypatch.setattr(Quote, "from_json", noted)
    reader = QuoteReader(connect("redis://nowhere"))
    reader.receive(table("a", quote(ONE, 100, 1), quote(TWO, 5, 1)))
    reader.receive(table("a", quote(ONE, 100, 1), quote(TWO, 6, 2)))
    assert read == [ONE, TWO, TWO]
    assert reader.hub.latest[TWO].seq == 2
    # The market process started again and counts from 1.
    reader.receive(table("b", quote(ONE, 100, 1), quote(TWO, 5, 1)))
    assert read[3:] == [ONE, TWO] and reader.hub.latest[TWO].seq == 1


async def test_a_new_sample_feed_starts_when_the_session_is_over(
    redis_server: RedisServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    made: list[MarketFeed] = []

    async def sample(settings: Settings) -> MarketFeed:
        provider = Provider()
        made.append(MarketFeed(provider, [ONE], clock=provider.clock))
        return made[-1]

    monkeypatch.setattr("harness_api.market.__main__._sample", sample)
    # The session of the first feed is over at once.
    monkeypatch.setattr("harness_api.market.__main__.sample_feed_over", lambda *_: len(made) == 1)
    process = Process(Settings(redis_url=redis_server.url))
    market = asyncio.create_task(work(process))
    try:
        async with reading(redis_server.url) as reader:

            async def heard() -> bool:
                return bool(reader.hub.latest)

            await until(heard, 30)
        assert len(made) == 2 and not market.done()
    finally:
        process.stop.set()
        await asyncio.wait_for(market, 10)


INFY = InstrumentId("NSE:INFY")


class LiveSource(Provider):
    """A real one, as far as the app can tell."""

    synthetic = False
    who = INFY


def live_prices_of(monkeypatch: pytest.MonkeyPatch, source: LiveSource) -> None:
    """An integration with a live price source and a key, as a real provider's will be."""

    async def feed(env: Settings, settings: NoSettings) -> MarketFeed:
        made = MarketFeed(source, [INFY], clock=source.clock)
        made.gate.prev_close[INFY] = Decimal(100)
        return made

    spec = IntegrationSpec(
        id="test_prices",
        title="Test prices",
        summary="For tests",
        category="data",
        licence="MIT",
        adds=("Live prices",),
        settings=NoSettings,
        env=(EnvValue("TEST_PRICES_KEY", "Key"),),
        processes=("market",),
        feed=feed,
        on_by_default=lambda env: True,
    )
    monkeypatch.setitem(cast(dict[str, AnySpec], catalogue()), spec.id, spec)


@asynccontextmanager
async def running(settings: Settings, provider: Any = None) -> AsyncIterator[Client]:
    """The market process and the API, as they run beside each other."""
    process = Process(settings)
    market = asyncio.create_task(work(process))
    app = create_app(settings, Overrides(provider=provider, warm_up=False))
    try:
        async with (
            app.router.lifespan_context(app),
            Client(transport=httpx.ASGITransport(app), base_url="http://localhost") as client,
        ):
            client.services = app.state.services
            yield client
    finally:
        process.stop.set()
        await asyncio.wait_for(market, 10)


def app_database(url: str, migrated: Path) -> None:
    if url.startswith("sqlite"):
        file = Path(url.removeprefix("sqlite+aiosqlite:///"))
        file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(migrated, file)


async def test_real_prices_go_from_a_live_source_to_the_api(
    redis_server: RedisServer,
    database_url: str,
    migrated: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_database(database_url, migrated)
    one, opened = Decimal(100), datetime(2026, 12, 18, 9, 15, tzinfo=IST)
    daily = TimeBar(INFY, "1d", opened, one, one, one, one, 1, "test")
    BarStore(tmp_path / "prices", synthetic=False).write([daily])
    source = LiveSource()
    live_prices_of(monkeypatch, source)
    settings = Settings(
        database_url=database_url,  # type: ignore[arg-type]  # Pydantic makes it a secret
        redis_url=redis_server.url,  # type: ignore[arg-type]
        market_provider="bhavcopy",
        market_data_dir=tmp_path / "prices",
        market_sync=False,
        integration_env={"TEST_PRICES_KEY": "key"},  # type: ignore[dict-item]
    )
    async with running(settings) as client:

        async def shows(quality: str) -> bool:
            batch = (await client.get("/api/v1/market/quotes?symbols=INFY")).json()
            assert not batch["meta"]["synthetic"]
            return [q["quality"] for q in batch["quotes"]] == [quality]

        async def status_says() -> str:
            data = (await client.get("/api/v1/status")).json()["data"]
            (live,) = [item["state"] for item in data if item["key"] == "live"]
            return str(live)

        await until(lambda: shows("ok"), 30)
        assert await status_says() == "ok"
        source.up = False
        await until(lambda: shows("stale"))
        assert await status_says() == "late"
        source.up = True
        await until(lambda: shows("ok"), 20)
        assert await status_says() == "ok"
        assert source.subscribed == 2


async def test_with_no_key_the_app_starts_on_sample_prices_and_says_so(
    redis_server: RedisServer,
    database_url: str,
    migrated: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_database(database_url, migrated)
    source = LiveSource()
    live_prices_of(monkeypatch, source)
    settings = Settings(
        database_url=database_url,  # type: ignore[arg-type]  # Pydantic makes it a secret
        redis_url=redis_server.url,  # type: ignore[arg-type]
        live_sample_ticks_per_second=2000,
    )
    async with running(settings, PROVIDER) as client:
        url = f"/api/v1/market/quotes?symbols={SYMBOL}"

        async def heard() -> bool:
            return bool((await client.get(url)).json()["quotes"])

        await until(heard, 30)
        batch = (await client.get(url)).json()
        assert batch["meta"]["synthetic"] and batch["quotes"][0]["quality"] == "simulated"
        assert source.subscribed == 0


async def test_real_prices_are_not_streamed_beside_sample_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    live_prices_of(monkeypatch, LiveSource())
    spec = catalogue()["test_prices"]
    for chosen, used in (("synthetic", False), ("bhavcopy", True)):
        settings = Settings(market_provider=chosen)  # type: ignore[arg-type]
        feeds = Feeds(settings)
        await feeds.start(spec, NoSettings())
        assert (feeds.first() is not None) is used
        health, detail = await feeds.health(spec)
        assert ("MARKET_PROVIDER=bhavcopy" in detail) is not used
        assert health is (Health.DOWN if used else Health.DEGRADED)


async def test_sample_and_real_prices_go_on_channels_of_their_own(
    redis_server: RedisServer,
) -> None:
    hub, redis = LiveHub(), connect(redis_server.url)
    hub.publish_quote(quote(ONE, 100, 1))
    clock = lambda: datetime.now(UTC)  # noqa: E731
    sender = asyncio.create_task(QuoteSender(hub, redis, clock).run())  # of sample prices
    real = QuoteReader(connect(redis_server.url), synthetic=False)
    reading_real = asyncio.create_task(real.run())
    try:
        async with reading(redis_server.url) as sample:

            async def heard() -> bool:
                return ONE in sample.hub.latest

            await until(heard)
            assert real.hub.latest == {} and not real.current
    finally:
        sender.cancel()
        reading_real.cancel()
        await asyncio.gather(sender, reading_real, return_exceptions=True)
        await redis.aclose()
