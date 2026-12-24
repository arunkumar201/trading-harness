"""The processes of one run: the app's own market, core and API, and the callers.

    python parts.py market|core|api|callers

Nothing in the app is changed. Each process runs the app's code and takes a time stamp around the
functions where a price or an order goes from one step to the next. All of them read the clock of
one machine. ``SETUP`` holds the settings as JSON.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import sys
import time
from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import httpx
import orjson
import uvicorn
from harness.domain import Instrument
from harness.market import SyntheticProvider
from harness_market import InstrumentId, LiveHub, MarketFeed, Quote, Tick
from harness_market.live import Subscription
from harness_market.providers import SampleSource
from harness_market.session import IST
from stamps import Recorder

SETUP: dict[str, Any] = json.loads(os.environ["SETUP"])
SENT = ',"sent_at":'
RECORDER = Recorder()


def planted(step: str) -> float:
    """The seconds to lose on purpose in this step, to prove that the report finds them."""
    return float(SETUP["plant"].get(step, 0)) / 1000


class Stocks(SyntheticProvider):
    """The sample companies, and as many more as the load asks for."""

    def __init__(self) -> None:
        super().__init__()
        known = list(self._instruments)
        for n in range(SETUP["stocks"] - len(known)):
            like = known[n % len(known)]
            symbol = f"LOAD{n:04d}"
            known.append(Instrument(symbol=symbol, name=f"{symbol} (demo)", sector=like.sector))
        self._instruments = known[: SETUP["stocks"]]


def feed_clock() -> datetime:
    """10:00 on the last trading day when the run began, so prices are taken at any hour."""
    return datetime.fromtimestamp(time.time() + SETUP["ahead"], IST)


def since(stamp: datetime) -> float:
    """Seconds since a time of the feed's clock."""
    return time.time() + SETUP["ahead"] - stamp.timestamp()


# --- market -------------------------------------------------------------------------------------


class LoadSource:
    """Ticks at a fixed rate. One that is handed over late keeps the time at which it was due."""

    name = "load"
    synthetic = True

    def __init__(self, last: dict[InstrumentId, Decimal]) -> None:
        self._last = last

    async def stream(self, instruments: Sequence[InstrumentId]) -> AsyncIterator[Tick]:
        rng = random.Random(7)  # noqa: S311 - made-up prices
        rate, names = SETUP["ticks_per_second"], list(self._last)
        began = time.time()
        for n in range(2**62):
            due = began + n / rate
            if (early := due - time.time()) > 0:
                await asyncio.sleep(early)
            elif n % 20 == 0:
                await asyncio.sleep(0)  # behind: let the others run as well
            who = rng.choice(names)
            self._last[who] += Decimal("0.05") * rng.choice((-1, 0, 1))
            RECORDER.add("generator", time.time() - due)
            now = feed_clock()
            yield Tick(who, self._last[who], 1, now, now, self.name, n + 1, synthetic=True)


def market() -> None:
    from harness_api.market import __main__ as app
    from harness_api.market import channel
    from harness_api.runtime import Process, run
    from harness_api.settings import Settings

    in_table: dict[InstrumentId, float] = {}
    taken: list[Quote] = []
    sent = 0
    on_tick, take, replace = MarketFeed.on_tick, Subscription.take, Subscription._quote

    def timed_on_tick(self: MarketFeed, tick: Tick) -> None:
        accepted = self.counts["accepted"]
        on_tick(self, tick)
        RECORDER.add("feed", since(tick.received_ts))
        RECORDER.counts["ticks"] += 1
        RECORDER.counts["feed_dropped"] += self.counts["accepted"] == accepted
        in_table[tick.instrument] = time.time()

    async def noted_take(self: Subscription) -> Any:
        found = await take(self)
        taken[:] = found[2]
        return found

    def counted_replace(self: Subscription, quote: Quote) -> None:
        RECORDER.counts["send_dropped"] += quote.instrument in self._quotes
        replace(self, quote)

    MarketFeed.on_tick = timed_on_tick  # type: ignore[method-assign]
    Subscription.take = noted_take  # type: ignore[method-assign]
    Subscription._quote = counted_replace  # type: ignore[method-assign]

    class Timed:
        """Redis, but each message also says when it was handed over, and the prices sent so far."""

        def __init__(self, redis: Any) -> None:
            self._redis = redis

        async def publish(self, name: str, message: str) -> None:
            nonlocal sent
            sending, taken[:] = list(taken), []
            await asyncio.sleep(planted("send"))
            now = time.time()
            for quote in sending:
                RECORDER.add("send", now - in_table[quote.instrument])
            sent += len(sending)
            await asyncio.sleep(planted("redis"))
            await self._redis.publish(name, f"{message[:-1]}{SENT}[{now!r},{sent}]}}")

    async def work(process: Process) -> None:
        provider = Stocks()
        source = SampleSource(provider)
        names, day = source.instruments(), provider.last_session()
        daily = source.daily(names, day - timedelta(days=10), day)
        feed = MarketFeed(
            LoadSource({b.instrument: b.close for b in daily}), names, clock=feed_clock
        )
        feed.load_previous_closes(daily)
        assert settings.redis_url is not None
        redis = channel.connect(settings.redis_url.get_secret_value())
        try:
            await app.stream_prices(process, feed, Timed(redis))  # type: ignore[arg-type]
        finally:
            await redis.aclose()

    settings = Settings()
    run("market", work, settings, settings.market_port)


# --- API ----------------------------------------------------------------------------------------


def api() -> None:
    from harness_api.app import create_app
    from harness_api.market.channel import QuoteReader
    from harness_api.quotes import LivePrices
    from harness_api.services import Overrides
    from harness_api.settings import Settings

    in_table: dict[InstrumentId, float] = {}
    asked: list[InstrumentId] = []
    message_sent, total_sent, arrived = 0.0, 0, 0
    receive, publish_quote = QuoteReader.receive, LiveHub.publish_quote
    batch, events, replace = LivePrices.batch, LivePrices.events, Subscription._quote

    def timed_receive(self: QuoteReader, data: bytes | str) -> None:
        nonlocal message_sent, total_sent, arrived
        text = data.decode() if isinstance(data, bytes) else data
        before = total_sent
        message_sent, total_sent = orjson.loads(text[text.rindex(SENT) + len(SENT) : -1])
        arrived = 0
        receive(self, data)
        # Below zero when a full table makes up for a message that got lost.
        RECORDER.counts["redis_dropped"] += total_sent - before - arrived if before else 0

    def timed_publish(self: LiveHub, quote: Quote) -> None:
        nonlocal arrived
        publish_quote(self, quote)
        in_table[quote.instrument] = now = time.time()
        RECORDER.add("redis", now - message_sent)
        RECORDER.add("tick_to_reader", since(quote.received_ts))
        arrived += 1

    def counted_replace(self: Subscription, quote: Quote) -> None:
        # The analysis and the alerts listen to every stock, and a screen to its own.
        RECORDER.counts["stream_dropped"] += (
            self.instruments is not None and quote.instrument in self._quotes
        )
        replace(self, quote)

    def noted_batch(self: LivePrices, names: Any) -> dict[str, Any]:
        asked[:] = names
        return batch(self, asked)

    async def timed_events(
        self: LivePrices, names: frozenset[InstrumentId], *rest: Any
    ) -> AsyncGenerator[bytes]:
        """Adds a comment line, which browsers skip: the time, and how many prices so far."""
        latest = self._prices.hub.latest
        shown: dict[InstrumentId, Quote] = {}
        total = 0
        stream = events(self, names, *rest)
        try:
            async for chunk in stream:
                # No await since ``batch`` ran, so ``asked`` and ``latest`` are this event's.
                new = [latest[n] for n in asked if n in latest and shown.get(n) is not latest[n]]
                known = [quote for quote in new if quote.instrument in shown]
                shown |= {quote.instrument: quote for quote in new}
                total += len(known)
                await asyncio.sleep(planted("stream"))
                now = time.time()
                if chunk.startswith(b"event"):
                    for quote in known:  # the first price can be older than this screen
                        RECORDER.add("stream", now - in_table[quote.instrument])
                yield f": {now!r} {total}\n".encode() + chunk
        finally:
            await stream.aclose()

    QuoteReader.receive = timed_receive  # type: ignore[method-assign]
    LiveHub.publish_quote = timed_publish  # type: ignore[method-assign]
    LivePrices.batch = noted_batch  # type: ignore[method-assign]
    LivePrices.events = timed_events  # type: ignore[method-assign]
    Subscription._quote = counted_replace  # type: ignore[method-assign]
    app = create_app(
        Settings(), Overrides(provider=Stocks(), provider_factory=Stocks, warm_up=False)
    )
    uvicorn.run(app, port=SETUP["api_port"], log_config=None, access_log=False)


# --- core ---------------------------------------------------------------------------------------


async def fill_account(old: int) -> None:
    from harness_api.audit import Audit
    from harness_api.context import Caller, set_caller
    from harness_api.core.repository import Repository
    from harness_api.db import create_engine, create_sessions, migrate
    from harness_api.paper import PaperService
    from harness_api.settings import Settings
    from orders import fill_up

    engine = create_engine(Settings().database_url.get_secret_value())
    await migrate(engine)
    provider = Stocks()
    service = PaperService(create_sessions(engine), provider, Audit("load"))
    service.repository = Repository(service.account_id)
    set_caller(Caller())
    await service.recover()
    await fill_up(service, provider.instruments()[0].symbol, old)
    await engine.dispose()


def core() -> None:
    import harness.paper
    from harness_api.core import service
    from harness_api.core.commands import PlaceOrder

    decide, handle = harness.paper.decide, service.Core._handle

    def timed_decide(*args: Any) -> Any:
        began = time.perf_counter()
        denial = decide(*args)
        RECORDER.add("risk", time.perf_counter() - began)
        return denial

    async def timed_handle(self: service.Core, request: Any) -> Any:
        began = time.perf_counter()
        order = isinstance(request.command, PlaceOrder)
        if order:
            await asyncio.sleep(planted("core"))
        result = await handle(self, request)
        if order:
            RECORDER.add("core", time.perf_counter() - began)
        return result

    if old := SETUP.get("old_orders"):
        asyncio.run(fill_account(old))
    harness.paper.decide = timed_decide
    service.Core._handle = timed_handle  # type: ignore[method-assign]
    service._provider = lambda kind: Stocks()  # type: ignore[assignment]
    sys.exit(asyncio.run(service.main()))


# --- callers ------------------------------------------------------------------------------------


async def browse(http: httpx.AsyncClient, names: list[str], started: asyncio.Event) -> None:
    """One screen: its own stocks, all the time."""
    seen: dict[str, str] = {}
    before = 0
    query = {"symbols": ",".join(names)}
    async with http.stream("GET", "/api/v1/market/stream", params=query, timeout=30) as reply:
        reply.raise_for_status()
        rest = b""
        async for part in reply.aiter_bytes():
            *found, rest = (rest + part).split(b"\n\n")
            for event in found:
                stamp, _, data = event.partition(b"\nevent: quotes\ndata: ")
                if not data:
                    continue  # a sign of life
                quotes = orjson.loads(data)["quotes"]
                now, (made, total), got = time.time(), stamp[2:].split(), 0
                for quote in quotes:
                    symbol, at = quote["symbol"], quote["time"]
                    if symbol not in seen:
                        seen[symbol] = at
                        continue
                    if seen.get(symbol) == at:
                        continue  # shown again, because it grew old
                    seen[symbol], got = at, got + 1
                    RECORDER.add("browser", now - float(made))
                    RECORDER.add("tick_to_browser", since(datetime.fromisoformat(at)))
                RECORDER.counts["browser_dropped"] += int(total) - before - got
                before = int(total)
                started.set()
    raise RuntimeError("The price stream ended")


async def trade(http: httpx.AsyncClient, symbol: str) -> None:
    """Orders at a fixed rate. Each is cancelled again, untimed, so that they don't pile up."""

    async def order(n: int) -> None:
        body = {
            "symbol": symbol,
            "side": "BUY",
            "quantity": 1,
            "client_order_id": f"load-{n}",
        }
        began = time.perf_counter()
        reply = await http.post("/api/v1/paper/orders", json=body)
        took = time.perf_counter() - began
        if reply.is_success and reply.json()["status"] != "REJECTED":
            RECORDER.add("order", took)
            await http.delete(f"/api/v1/paper/orders/{reply.json()['id']}")
        else:
            RECORDER.counts["order_dropped"] += 1
            print("order refused:", reply.text[:300], flush=True)

    async with asyncio.TaskGroup() as sending:
        began = time.monotonic()
        for n in range(2**62):
            await asyncio.sleep(max(0.0, began + n / SETUP["orders_per_second"] - time.monotonic()))
            sending.create_task(order(n))


async def callers() -> None:
    provider = Stocks()
    names = [i.symbol for i in provider.instruments()]
    closes = {n: provider.bars(n, start=provider.last_session())[0][-1].close for n in names}
    rng = random.Random(7)  # noqa: S311 - which stocks a screen shows
    async with (
        httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{SETUP['api_port']}",
            headers={"Authorization": f"Bearer {os.environ['HARNESS_API_TOKEN']}"},
            limits=httpx.Limits(max_connections=None),
            timeout=30,
            trust_env=False,
        ) as http,
        asyncio.TaskGroup() as running,
    ):
        screens = [asyncio.Event() for _ in range(SETUP["clients"])]
        for started in screens:
            running.create_task(browse(http, rng.sample(names, SETUP["watch"]), started))
        running.create_task(trade(http, min(closes, key=lambda n: closes[n])))
        for started in screens:
            await started.wait()
        await asyncio.to_thread(Path("callers.ready").touch)


if __name__ == "__main__":
    part = sys.argv[1]
    RECORDER.listen(Path(f"{part}.json"))
    if part == "callers":
        asyncio.run(callers())
    else:
        {"market": market, "api": api, "core": core}[part]()
