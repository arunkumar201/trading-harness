"""Live prices over HTTP, as the web app reads them."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from api_support import PROVIDER, Connect, until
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


def body(frame: bytes) -> dict[str, Any]:
    head, data = frame.decode().strip().split("\n")
    assert head == "event: quotes"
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
    async with asyncio.timeout(10):
        assert shown(await anext(stream)) == {
            SYMBOL: (101, "simulated"),
            SYMBOLS[1]: (201, "simulated"),
        }
        # The reader is slow: it gets the newest price only.
        desk.play(tick("10:00:02", 102), tick("10:00:03", 103))
        assert shown(await anext(stream)) == {SYMBOL: (103, "simulated")}
        # Nothing new arrives, so the prices grow old and the stream says so.
        desk.now = at("10:05:00")
        assert shown(await anext(stream)) == {SYMBOL: (103, "stale"), SYMBOLS[1]: (201, "stale")}
        desk.play(tick("10:05:01", 104))
        assert shown(await anext(stream)) == {SYMBOL: (104, "simulated")}
    await stream.aclose()
    assert desk.feed.hub.subscribers == 0


async def test_a_quiet_stream_starts_at_once_and_stays_open() -> None:
    stream = Desk().live.events(frozenset({FIRST}), keep_alive=0.01)
    async with asyncio.timeout(5):
        first = body(await anext(stream))
        assert first["quotes"] == [] and first["meta"]["synthetic"] is True
        assert await anext(stream) == b": still working\n\n"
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
