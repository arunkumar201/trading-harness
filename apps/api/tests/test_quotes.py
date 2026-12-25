"""Live prices over HTTP, as the web app reads them."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from api_support import PROVIDER, Client, Connect, until
from harness_api.http import dumps
from harness_api.market.channel import QuoteReader, QuoteSender
from harness_api.market.channel import connect as redis_at
from harness_api.quotes import LivePrices
from harness_market import Flag, InstrumentId, LiveHub, MarketFeed, Phase, Quality, Quote, Tick
from harness_market.session import IST

SYMBOLS = [i.symbol for i in PROVIDER.instruments()]
SYMBOL = SYMBOLS[0]
FIRST, SECOND = (InstrumentId.of(symbol) for symbol in SYMBOLS[:2])
FIELDS = {
    *("symbol", "last", "open", "high", "low", "prev_close", "volume", "time", "quality"),
}


def at(clock: str) -> datetime:
    return datetime.fromisoformat(f"2026-12-21T{clock}+05:30")


class NoSource:
    name = "test"
    synthetic = True

    async def stream(self, instruments: Sequence[InstrumentId]) -> AsyncIterator[Tick]:
        await asyncio.sleep(3600)
        yield tick("10:00:00", 1)


def tick(clock: str, price: float, who: InstrumentId = FIRST, quantity: int = 10) -> Tick:
    when = at(clock)
    return Tick(who, Decimal(str(price)), quantity, when, when, "test", synthetic=True)


class Desk:
    """A feed whose clock and ticks the test decides."""

    def __init__(self) -> None:
        self.now = at("10:00:00")
        self.feed = MarketFeed(NoSource(), [FIRST, SECOND], clock=lambda: self.now)
        self.feed.gate.prev_close = {FIRST: Decimal(100), SECOND: Decimal(200)}
        self.live = LivePrices(self.feed, PROVIDER)

    def play(self, *ticks: Tick) -> None:
        for one in ticks:
            self.now = one.received_ts
            self.feed.on_tick(one)


def body(frame: bytes, event: str = "quotes") -> dict[str, Any]:
    head, data = frame.decode().strip().split("\n")
    assert head == f"event: {event}"
    found: dict[str, Any] = json.loads(data.removeprefix("data: "))
    return found


def shown(frame: bytes) -> dict[str, tuple[float, str]]:
    return {q["symbol"]: (q["last"], q["quality"]) for q in body(frame)["quotes"]}


async def test_a_quote_carries_the_day_so_far() -> None:
    desk = Desk()
    desk.play(tick("10:00:01", 101), tick("10:00:02", 99), tick("10:00:03", 103.5))
    (quote,) = desk.live.batch({FIRST, SECOND})["quotes"]  # the second has no price yet
    assert quote == {
        "symbol": SYMBOL,
        "last": 103.5,
        "open": 101,
        "high": 103.5,
        "low": 99,
        "prev_close": 100,
        "volume": 30,
        "time": at("10:00:03"),
        "quality": "simulated",
    }


async def test_the_shared_text_of_a_price_says_what_the_batch_says() -> None:
    desk = Desk()
    both, one = {FIRST, SECOND}, {SECOND}

    def same() -> None:
        for names in (both, one, set[InstrumentId]()):
            assert desk.live.batch_json(names) == dumps(desk.live.batch(names))

    same()
    desk.play(tick("10:00:01", 101))
    same()
    desk.play(tick("10:00:02", 102), tick("10:00:02", 201, SECOND))
    same()
    fresh = desk.live.batch_json(both)
    desk.now = at("10:05:00")  # no new price, but these have grown old
    same()
    assert fresh.count(b'"simulated"') == 2 == desk.live.batch_json(both).count(b'"stale"')


async def test_a_quote_without_a_previous_close_is_left_out() -> None:
    desk = Desk()
    desk.feed.gate.prev_close = {}
    desk.play(tick("10:00:01", 101))
    assert desk.live.batch({FIRST})["quotes"] == []


async def test_the_stream_sends_everything_and_then_only_changes() -> None:
    desk = Desk()
    desk.play(tick("10:00:01", 101), tick("10:00:01", 201, SECOND))
    stream = desk.live.events(frozenset({FIRST, SECOND}))
    numbers = []

    async def next_prices() -> dict[str, tuple[float, str]]:
        frame = await anext(stream)
        numbers.append(body(frame)["seq"])
        return shown(frame)

    async with asyncio.timeout(10):
        assert await next_prices() == {
            SYMBOL: (101, "simulated"),
            SYMBOLS[1]: (201, "simulated"),
        }
        # The reader is slow: it gets the newest price only.
        desk.play(tick("10:00:02", 102), tick("10:00:03", 103))
        assert await next_prices() == {SYMBOL: (103, "simulated")}
        # Nothing new arrives, so the prices grow old and the stream says so.
        desk.now = at("10:05:00")
        assert await next_prices() == {SYMBOL: (103, "stale"), SYMBOLS[1]: (201, "stale")}
        desk.play(tick("10:05:01", 104))
        assert await next_prices() == {SYMBOL: (104, "simulated")}
    assert numbers == [1, 2, 3, 4]  # a client that sees a jump has lost a message
    await stream.aclose()
    assert desk.feed.hub.subscribers == 0


async def test_a_quiet_stream_starts_at_once_and_stays_open() -> None:
    stream = Desk().live.events(frozenset({FIRST}), keep_alive=0.01)
    async with asyncio.timeout(5):
        first = body(await anext(stream))
        assert first["quotes"] == [] and first["meta"]["synthetic"] is True
        assert await anext(stream) == b": still working\n\n"
    await stream.aclose()


async def test_a_quiet_stream_gives_a_sign_of_life_every_two_seconds() -> None:
    stream = Desk().live.events(frozenset({FIRST}))
    async with asyncio.timeout(10):
        await anext(stream)
        for _ in range(2):
            assert await anext(stream) == b": still working\n\n"
    await stream.aclose()


async def test_a_corrected_bar_is_sent_on_the_stream() -> None:
    desk = Desk()
    desk.play(tick("10:00:01", 101))
    stream = desk.live.events(frozenset({FIRST}))
    async with asyncio.timeout(10):
        await anext(stream)
        # Another stock's trade closes the 10:00 bar. A closed bar alone is not news here.
        desk.play(tick("10:01:10", 201, SECOND))
        late = replace(tick("10:00:30", 105), received_ts=at("10:01:11"))
        desk.play(late)
        assert body(await anext(stream))["seq"] == 2  # the late trade is also the newest price
        assert body(await anext(stream), "bar.corrected") == {
            "seq": 3,
            "symbol": SYMBOL,
            "interval": "1m",
            "bar": {
                "time": "2026-12-21T04:30:00+00:00",
                **{"open": 101, "high": 105, "low": 101, "close": 105, "volume": 20},
            },
        }
    assert desk.live.bars(SYMBOL, "1m")["bars"][0]["close"] == 105
    await stream.aclose()


async def test_intraday_bars_are_grouped_from_the_open() -> None:
    desk = Desk()
    desk.play(
        *(tick("10:00:01", 101), tick("10:00:40", 104), tick("10:04:00", 99)),
        tick("10:05:00", 102),
    )
    minutes = desk.live.bars(SYMBOL, "1m")
    assert [(b["time"], b["close"]) for b in minutes["bars"]] == [
        (at("10:00:00"), 104),
        (at("10:04:00"), 99),
        (at("10:05:00"), 102),
    ]
    five = desk.live.bars(SYMBOL, "5m")
    assert five["interval"] == "5m" and five["symbol"] == SYMBOL
    assert five["bars"][0] == {
        "time": at("10:00:00").astimezone(UTC),
        **{"open": 101, "high": 104, "low": 99, "close": 99, "volume": 30},
    }
    # An hour counts from 09:15, as on the exchange.
    assert [b["time"] for b in desk.live.bars(SYMBOL, "1h")["bars"]] == [at("09:15:00")]
    assert five["meta"].synthetic and five["meta"].as_of == at("10:00:00").date()
    assert "The first bar is at 10:00 IST. Earlier ones aren't kept." in five["meta"].issues


async def test_the_routes_serve_the_sample_feed(connect: Connect) -> None:
    async with connect(live_sample_ticks_per_second=2000) as client:
        found: dict[str, Any] = {}

        async def ready() -> bool:
            names = f"NSE:{SYMBOL.lower()},NOSUCH,<b>"
            reply = await client.get("/api/v1/market/quotes", params={"symbols": names})
            assert reply.status_code == 200, reply.text
            found.update(reply.json())
            return bool(found["quotes"])

        await until(ready)
        (quote,) = found["quotes"]
        assert quote.keys() == FIELDS and quote["symbol"] == SYMBOL
        assert quote["quality"] == "simulated" and found["meta"]["synthetic"] is True

        for interval in ("1m", "5m", "15m", "1h"):
            reply = await client.get(f"/api/v1/market/bars/{SYMBOL}?interval={interval}")
            series = reply.json()
            assert series["interval"] == interval and series["meta"]["synthetic"] is True
            assert series["bars"][0].keys() == {"time", "open", "high", "low", "close", "volume"}
        daily = (await client.get(f"/api/v1/market/bars/{SYMBOL}?interval=1d&days=30")).json()
        assert daily["interval"] == "1d" and "date" in daily["bars"][0]


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [
        ("quotes", 422, "invalid_request"),
        ("stream", 422, "invalid_request"),
        (f"bars/{SYMBOL}?interval=2m", 422, "invalid_request"),
        ("bars/NOSUCH?interval=5m", 404, "unknown_symbol"),
    ],
)
async def test_bad_requests(connect: Connect, path: str, status: int, code: str) -> None:
    async with connect(live_sample_ticks_per_second=40) as client:
        reply = await client.get(f"/api/v1/market/{path}")
        assert (reply.status_code, reply.json()["error"]["code"]) == (status, code)


async def test_without_a_feed_the_app_says_so(client: httpx.AsyncClient) -> None:
    for path in ("quotes?symbols=A", "stream?symbols=A", f"bars/{SYMBOL}?interval=5m"):
        reply = await client.get(f"/api/v1/market/{path}")
        assert (reply.status_code, reply.json()["error"]["code"]) == (404, "not_found")
        assert "no live price feed" in reply.json()["error"]["message"]


async def test_live_prices_need_a_login(connect: Connect) -> None:
    async with connect(live_sample_ticks_per_second=40, harness_api_token="t" * 32) as client:
        for path in ("quotes?symbols=A", "stream?symbols=A", f"bars/{SYMBOL}?interval=5m"):
            assert (await client.get(f"/api/v1/market/{path}")).status_code == 401


STREAM = "/api/v1/market/stream"


class Reader:
    """A browser on the price stream that can stop reading, so the server's send waits for it."""

    def __init__(self, client: Client) -> None:
        self.status = 0
        self.refusal: dict[str, Any] = {}
        self.reading = asyncio.Event()
        self.reading.set()
        self._got: asyncio.Queue[bytes] = asyncio.Queue()
        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},  # as uvicorn says
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": STREAM,
            "raw_path": STREAM.encode(),
            "root_path": "",
            "query_string": f"symbols={SYMBOL}".encode(),
            "headers": [(b"host", b"localhost")],
            "client": ("127.0.0.1", 5000),
            "server": ("localhost", 80),
        }
        assert isinstance(client._transport, httpx.ASGITransport)
        self.task = asyncio.ensure_future(client._transport.app(scope, self._stay, self._send))

    async def _stay(self) -> dict[str, Any]:
        return await asyncio.get_running_loop().create_future()

    async def _send(self, message: Any) -> None:
        if message["type"] == "http.response.start":
            self.status = message["status"]
        elif self.status != 200:
            self.refusal = json.loads(message["body"])
        elif message["body"]:
            self._got.put_nowait(message["body"])
            await self.reading.wait()

    async def price(self) -> float:
        async with asyncio.timeout(10):
            return shown(await self._got.get())[SYMBOL][0]


async def test_a_slow_client_skips_to_the_newest_and_a_fast_one_gets_every_change(
    connect: Connect,
) -> None:
    async with connect() as client:
        desk = Desk()
        client.services.live = desk.live
        desk.play(tick("10:00:01", 101))
        slow, fast = Reader(client), Reader(client)
        try:
            assert await slow.price() == await fast.price() == 101
            assert slow.status == fast.status == 200
            slow.reading.clear()
            desk.play(tick("10:00:02", 102))
            assert await slow.price() == await fast.price() == 102  # and now slow is stuck
            for second in range(3, 9):
                desk.play(tick(f"10:00:0{second}", 100 + second))
                assert await fast.price() == 100 + second
            slow.reading.set()
            assert await slow.price() == 108
        finally:
            await close(slow, fast)
        assert desk.feed.hub.subscribers == 0


async def close(*readers: Reader) -> None:
    for reader in readers:
        reader.task.cancel()
    await asyncio.gather(*(reader.task for reader in readers), return_exceptions=True)


async def test_a_client_that_stops_reading_is_dropped_and_others_still_get_prices(
    connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("harness_api.quotes.SEND_SECONDS", 0.2)  # five seconds outside tests
    async with connect() as client:
        desk = Desk()
        client.services.live = desk.live
        desk.play(tick("10:00:01", 101))
        stuck, fast = Reader(client), Reader(client)
        try:
            assert await stuck.price() == await fast.price() == 101
            stuck.reading.clear()
            desk.play(tick("10:00:02", 102))
            assert await fast.price() == 102
            async with asyncio.timeout(10):
                await stuck.task  # the server gives up on it
            assert desk.feed.hub.subscribers == 1
            desk.play(tick("10:00:03", 103))
            assert await fast.price() == 103
        finally:
            await close(stuck, fast)
        assert desk.feed.hub.subscribers == 0


async def test_a_caller_has_a_limited_number_of_streams(
    connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("harness_api.quotes.MAX_STREAMS", 2)
    async with connect() as client:
        desk = Desk()
        client.services.live = desk.live
        desk.play(tick("10:00:01", 101))
        first, second = Reader(client), Reader(client)
        try:
            assert await first.price() == await second.price() == 101
            third = Reader(client)
            async with asyncio.timeout(10):
                await third.task
            assert third.status == 429
            assert third.refusal["error"]["code"] == "too_many_requests"
            assert "2 live price streams open" in third.refusal["error"]["message"]
            assert desk.feed.hub.subscribers == 2
            await close(first)  # which makes room
            fourth = Reader(client)
            try:
                assert await fourth.price() == 101
            finally:
                await close(fourth)
        finally:
            await close(first, second)


# Without a live feed the stream ends in a 404, so a request that got past the check ends too.
@pytest.mark.parametrize(
    ("origins", "status"),
    [
        ([], 404),  # what a browser sends to its own site, and what a script sends
        (["http://localhost"], 404),
        (["http://localhost:3100"], 404),  # in CORS_ORIGINS
        (["http://evil.example"], 403),
        (["http://localhost.evil.example"], 403),
        (["null"], 403),
        (["http://localhost", "http://evil.example"], 403),
    ],
)
@pytest.mark.parametrize("password", [None, "correct horse battery"])
async def test_the_stream_refuses_another_site(
    connect: Connect, origins: list[str], status: int, password: str | None
) -> None:
    async with connect(harness_password=password) as client:
        if password:
            own = {"Origin": "http://localhost"}
            sent = await client.post("/api/v1/session", json={"password": password}, headers=own)
            assert sent.status_code == 204
        headers = [("Origin", origin) for origin in origins]
        reply = await client.get(STREAM, params={"symbols": SYMBOL}, headers=headers)
        assert reply.status_code == status


async def test_a_stream_takes_at_most_500_symbols(connect: Connect) -> None:
    async with connect() as client:
        desk = Desk()
        client.services.live = desk.live
        asked: list[str] = []

        async def once(names: frozenset[InstrumentId]) -> AsyncGenerator[bytes]:
            asked.extend(names)
            yield b": done\n\n"

        desk.live.events = once  # type: ignore[method-assign, assignment]  # the real one never ends
        names = [SYMBOL, *(f"X{n}" for n in range(499))]
        most = await client.get(STREAM, params={"symbols": ",".join([*names, SYMBOL])})
        assert (most.status_code, asked) == (200, [FIRST])
        reply = await client.get(STREAM, params={"symbols": ",".join([*names, "X499"])})
        assert (reply.status_code, reply.json()["error"]["code"]) == (422, "invalid_request")
        assert "at most 500" in reply.json()["error"]["message"]


def message(sender: QuoteSender, *quotes: Quote, stale: Sequence[InstrumentId] = ()) -> str:
    return sender._message(quotes, stale)


def heard(price: float, seq: int, volume: int, when: datetime) -> Quote:
    value = Decimal(str(price))
    return Quote(
        *(FIRST, value, when, when, Phase.CONTINUOUS, "test", volume, Decimal(100)),
        flags=frozenset({Flag.SYNTHETIC}),
        seq=seq,
        quality=Quality.SIMULATED,
        **{"day_open": Decimal(90), "day_high": Decimal(120), "day_low": Decimal(80)},
    )


async def test_prices_from_the_market_process_make_the_same_answers() -> None:
    now = datetime.now(UTC)
    start = datetime(2026, 12, 21, 10, 0, 30, tzinfo=IST)
    redis = redis_at("redis://127.0.0.1:1/0")  # never called
    sender = QuoteSender(LiveHub(), redis, lambda: start + (datetime.now(UTC) - now))
    reader = QuoteReader(redis)
    live = LivePrices(reader, PROVIDER)
    assert live.batch({FIRST})["quotes"] == [] and live.bars(SYMBOL, "1m")["bars"] == []

    # A price from before this reader began must not become a bar of one price.
    reader.receive(message(sender, heard(95, 1, 500, start - timedelta(minutes=10))))
    assert live.bars(SYMBOL, "1m")["bars"] == []
    reader.receive(message(sender, heard(101, 2, 510, start)))
    reader.receive(message(sender, heard(103, 5, 560, start + timedelta(seconds=10))))
    (bar,) = live.bars(SYMBOL, "5m")["bars"]
    assert (bar["open"], bar["close"], bar["volume"]) == (101, 103, 50)
    (quote,) = live.batch({FIRST})["quotes"]
    assert (quote["open"], quote["high"], quote["low"]) == (90, 120, 80)
    assert quote["quality"] == "simulated"

    reader.receive(message(sender, stale=[FIRST]))
    assert live.batch({FIRST})["quotes"][0]["quality"] == "stale"
    reader.receive(message(sender, heard(104, 6, 570, start + timedelta(seconds=20))))
    assert live.batch({FIRST})["quotes"][0]["quality"] == "simulated"
    reader._heard = -100.0  # the market process or Redis has been gone for a while
    assert live.batch({FIRST})["quotes"][0]["quality"] == "stale"


async def test_a_bar_built_from_market_process_prices_is_corrected_on_the_stream() -> None:
    now = datetime.now(UTC)
    start = datetime(2026, 12, 21, 10, 0, 30, tzinfo=IST)
    redis = redis_at("redis://127.0.0.1:1/0")  # never called
    sender = QuoteSender(LiveHub(), redis, lambda: start + (datetime.now(UTC) - now))
    reader = QuoteReader(redis)
    reader.receive(message(sender, heard(101, 1, 510, start)))
    stream = LivePrices(reader, PROVIDER).events(frozenset({FIRST}))
    async with asyncio.timeout(10):
        await anext(stream)
        # Another stock's price closes the 10:00 bar, then a trade from inside it arrives.
        other = heard(201, 2, 10, start + timedelta(seconds=40))
        reader.receive(message(sender, replace(other, instrument=SECOND)))
        reader.receive(message(sender, heard(105, 3, 520, start + timedelta(seconds=20))))
        await anext(stream)  # the price
        corrected = body(await anext(stream), "bar.corrected")
    assert (corrected["symbol"], corrected["bar"]["close"]) == (SYMBOL, 105)
    await stream.aclose()


async def test_bars_say_what_an_outage_of_the_source_may_have_cost() -> None:
    now = [datetime(2026, 12, 21, 10, 0, 30, tzinfo=IST)]
    redis = redis_at("redis://127.0.0.1:1/0")  # never called
    sender = QuoteSender(LiveHub(), redis, lambda: now[0])
    reader = QuoteReader(redis)
    reader.clock = lambda: now[0]  # type: ignore[method-assign]
    live = LivePrices(reader, PROVIDER)

    def hear(clock: str, seq: int, quality: Quality = Quality.SIMULATED, told: str = "") -> None:
        now[0] = at(told or clock)
        price = heard(100 + seq, seq, 500 + seq, at(clock))
        reader.receive(message(sender, replace(price, quality=quality)))

    def missed() -> dict[str, bool]:
        return {f"{b.start:%H:%M}": Flag.GAP in b.flags for b in reader.builder.current(FIRST)}

    hear("10:00:30", 1)  # the reader joined inside this minute
    hear("10:01:10", 2)
    assert missed() == {"10:00": True, "10:01": False}
    hear("10:01:10", 3, Quality.STALE, told="10:01:20")  # the source dropped
    assert missed() == {"10:00": True, "10:01": True}
    hear("10:04:05", 4)
    hear("10:05:02", 5)
    assert missed() == {"10:00": True, "10:01": True, "10:04": True, "10:05": False}
    assert any("miss trades" in issue for issue in live.bars(SYMBOL, "1m")["meta"].issues)


@pytest.mark.parametrize(
    ("priced", "looked", "old"),
    [
        ("10:00:00", "10:00:05", False),
        ("10:00:00", "10:05:00", True),  # the market is open and nothing comes
        ("15:29:59", "17:00:00", False),  # the market is shut: this is the close
    ],
)
def test_the_newest_price_is_old_only_while_it_could_have_moved(
    priced: str, looked: str, old: bool
) -> None:
    source, now = NoSource(), [at(priced)]
    source.synthetic = False
    feed = MarketFeed(source, [FIRST], clock=lambda: now[0])
    feed.on_tick(replace(tick(priced, 100), synthetic=False))
    now[0] = at(looked)
    assert LivePrices(feed, PROVIDER).newest() == (at(priced), False, old)
