from __future__ import annotations

import asyncio
import gzip
import json
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from harness.brokers import KeyField
from harness.brokers.errors import BrokerError, LoginEnded, OutcomeUnknown, Rejected
from harness.brokers.testing import assert_broker_contract
from harness.brokers.trading import LiveOrder
from harness.brokers.upstox import (
    SymbolList,
    Upstox,
    UpstoxTrader,
    _instrument_keys,
    connectors,
)
from harness.brokers.wire import new_client

KEYS = {
    "api_key": "key-1",
    "api_secret": "secret-1",
    "redirect_url": "https://app.test/back?a=1",
}
ORDER = LiveOrder(
    symbol="JOCIL",
    exchange="NSE",
    side="BUY",
    quantity=3,
    price=Decimal("171.05"),
    client_order_id="abc12345",
)

LOGIN = {"email": "x", "user_id": "AB1234", "is_active": True, "access_token": "tok-1"}
PROFILE = {"status": "success", "data": {"user_id": "AB1234", "broker": "UPSTOX"}}
HOLDING = {
    "isin": "INE528G01035",
    "quantity": 36,
    "trading_symbol": "YESBANK",
    "last_price": 17.05,
    "pnl": -61.2,
    "instrument_token": "NSE_EQ|INE528G01035",
    "average_price": 18.75,
    "t1_quantity": 0,
    "exchange": "NSE",
}
OPTION = {
    "exchange": "NFO",
    "instrument_token": "NSE_FO|52618",
    "average_price": 2.65,
    "quantity": 15,
    "last_price": 1.75,
    "trading_symbol": "BANKNIFTY23OCT38000PE",
    "buy_price": 2.65,
    "sell_price": 0.0,
}
SHORT = OPTION | {
    "exchange": "BSE",
    "instrument_token": "BSE_EQ|INE062A01020",
    "trading_symbol": "SBIN",
    "quantity": -2,
    "average_price": None,
    "sell_price": 571.1,
    "last_price": 570.0,
}
FUNDS = {
    "status": "success",
    "data": {
        "available_to_trade": {
            "total": 5379.03,
            "cash_available_to_trade": {"total": 5117.34},
            "pledge_available_to_trade": {"total": 261.69},
        }
    },
}
BOOK_ROW = {
    "exchange": "NSE",
    "price": 571.0,
    "quantity": 2,
    "status": "complete",
    "tag": None,
    "trading_symbol": "SBIN-EQ",
    "transaction_type": "BUY",
    "filled_quantity": 2,
    "order_id": "231019025562880",
}
LISTED = {
    "segment": "NSE_EQ",
    "name": "JOCIL LIMITED",
    "exchange": "NSE",
    "instrument_type": "EQ",
    "instrument_key": "NSE_EQ|INE839G01010",
    "trading_symbol": "JOCIL",
}
PLACED = {"status": "success", "data": {"order_ids": ["1644490272000"]}, "metadata": {"latency": 3}}

PLACE = "POST api-hft.upstox.com/v3/order/place"
CANCEL = "DELETE api-hft.upstox.com/v3/order/cancel"
BOOK = "GET api.upstox.com/v2/order/retrieve-all"
LIST = "GET assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
FUND = "GET api.upstox.com/v3/user/get-funds-and-margin"
HELD = "GET api.upstox.com/v2/portfolio/long-term-holdings"
OPEN = "GET api.upstox.com/v2/portfolio/short-term-positions"
TOKEN = "POST api.upstox.com/v2/login/authorization/token"
OUT = "DELETE api.upstox.com/v2/logout"


def failure(code: str, message: str = "Broker words") -> dict[str, Any]:
    return {"status": "error", "errors": [{"error_code": code, "message": message}]}


class Site:
    """Upstox, as its documents show it."""

    def __init__(self) -> None:
        self.answers: dict[str, Any] = {
            TOKEN: LOGIN,
            "GET api.upstox.com/v2/user/profile": PROFILE,
            HELD: {"status": "success", "data": [HOLDING]},
            OPEN: {"status": "success", "data": [OPTION, SHORT]},
            FUND: FUNDS,
            OUT: {"status": "success", "data": True},
            BOOK: [BOOK_ROW, BOOK_ROW | {"tag": "abc12345", "order_id": "2", "status": "open"}],
            LIST: gzip.compress(json.dumps([LISTED]).encode()),
            PLACE: PLACED,
            CANCEL: {"status": "success", "data": {"order_id": "1644490272000"}},
        }
        self.seen: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        name = f"{request.method} {request.url.host}{request.url.path}"
        answer = self.answers[name]
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, httpx.Response):
            return answer
        if isinstance(answer, bytes):
            return httpx.Response(200, content=answer)
        return httpx.Response(200, json=answer)

    def count(self, name: str) -> int:
        return Counter(f"{r.method} {r.url.host}{r.url.path}" for r in self.seen)[name]


def made(
    site: Callable[..., Any], now: Callable[[], datetime] = lambda: datetime.now(UTC)
) -> tuple[Upstox, UpstoxTrader]:
    [broker], [trader] = connectors(new_client(httpx.MockTransport(site)), now)
    assert isinstance(broker, Upstox) and isinstance(trader, UpstoxTrader)
    return broker, trader


async def test_it_logs_in_reads_and_logs_out() -> None:
    site = Site()
    broker, _ = made(site)
    seen = await assert_broker_contract(broker, "code-1", KEYS)

    [yes] = seen.holdings
    assert (yes.symbol, yes.market, yes.asset_type) == ("YESBANK", "NSE", "equity")
    assert (yes.quantity, yes.average_price, yes.last_price) == (
        36,
        Decimal("18.75"),
        Decimal("17.05"),
    )
    assert (yes.value, yes.profit) == (Decimal("613.80"), Decimal("-61.20"))
    [short] = seen.positions  # the option is left out, as the notice says
    assert (short.symbol, short.quantity, short.average_price) == ("SBIN", -2, Decimal("571.1"))
    assert short.profit == Decimal("2.20")
    assert [(c.currency, c.amount) for c in seen.cash] == [("INR", Decimal("5117.34"))]

    form = httpx.QueryParams(site.seen[0].content.decode())
    assert dict(form) == {
        "code": "code-1",
        "client_id": "key-1",
        "client_secret": "secret-1",
        "redirect_uri": KEYS["redirect_url"],
        "grant_type": "authorization_code",
    }
    assert site.seen[1].headers["Authorization"] == "Bearer tok-1"
    assert site.count(OUT) == 1
    assert site.count(LIST) == 0  # reading never needs the big list


def test_the_login_page_gets_the_state_and_no_secret() -> None:
    url = httpx.URL(made(Site())[0].login_url("state/1", KEYS) or "")
    assert (url.host, url.path) == ("api.upstox.com", "/v2/login/authorization/dialog")
    assert dict(url.params) == {
        "response_type": "code",
        "client_id": "key-1",
        "redirect_uri": KEYS["redirect_url"],
        "state": "state/1",
    }


@pytest.mark.parametrize(
    ("now", "end"),
    [
        ("2026-12-24T02:30:00+05:30", "2026-12-24T03:30:00+05:30"),
        ("2026-12-24T03:30:00+05:30", "2026-12-25T03:30:00+05:30"),
        ("2026-12-24T18:00:00+05:30", "2026-12-25T03:30:00+05:30"),
    ],
)
async def test_the_login_ends_at_half_past_three(now: str, end: str) -> None:
    broker, _ = made(Site(), lambda: datetime.fromisoformat(now))
    session = await broker.exchange("c", KEYS)
    assert session.expires_at == datetime.fromisoformat(end)
    assert session.account_label == "AB1234"


async def test_reads_run_at_the_same_time() -> None:
    site, together = Site(), asyncio.Barrier(3)

    async def slow(request: httpx.Request) -> httpx.Response:
        async with asyncio.timeout(2):
            await together.wait()
        return site(request)

    assert (await made(slow)[0].portfolio("t")).holdings


async def test_cash_is_empty_while_upstox_closes_it_at_night() -> None:
    site = Site()
    site.answers[FUND] = httpx.Response(423, json=failure("UDAPI100072"))
    seen = await made(site)[0].portfolio("t")
    assert seen.holdings and seen.cash == []


async def test_another_fault_of_the_funds_call_is_not_hidden() -> None:
    site = Site()
    site.answers[FUND] = httpx.Response(500)
    with pytest.raises(BrokerError):
        await made(site)[0].portfolio("t")


@pytest.mark.parametrize("status", [400, 401])
async def test_an_expired_token(status: int) -> None:
    site = Site()
    ended = httpx.Response(status, json=failure("UDAPI100050"))
    site.answers |= dict.fromkeys((HELD, PLACE, OUT), ended)
    broker, trader = made(site)
    with pytest.raises(LoginEnded):
        await broker.portfolio("t")
    with pytest.raises(LoginEnded):
        await trader.place("t", ORDER)
    await broker.logout("t")  # already out


@pytest.mark.parametrize(
    "bad",
    [{}, {"data": None}, {"data": [{"quantity": 1}]}, {"data": [HOLDING | {"quantity": "x"}]}],
)
async def test_a_malformed_answer(bad: Any) -> None:
    site = Site()
    site.answers[HELD] = bad
    with pytest.raises(BrokerError, match="can't be read"):
        await made(site)[0].portfolio("t")


async def test_a_key_that_was_not_copied_well() -> None:
    site = Site()
    with pytest.raises(BrokerError, match="API secret"):
        await made(site)[0].exchange("c", KEYS | {"api_secret": " "})
    assert not site.seen


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/v3/order/place"),
        ("POST", "/v2/order/place"),
        ("DELETE", "/v3/order/cancel"),
        ("PUT", "/v3/order/modify"),
    ],
)
async def test_the_reading_side_cannot_reach_an_order(method: str, path: str) -> None:
    site = Site()
    with pytest.raises(RuntimeError, match="may not send"):
        await made(site)[0]._wire.request(method, path, body={})
    assert not site.seen


def test_the_keys_that_are_secret() -> None:
    fields: tuple[KeyField, ...] = Upstox.keys
    assert {f.name: f.secret for f in fields} == {
        "api_key": True,
        "api_secret": True,
        "redirect_url": False,
    }


async def test_place_sends_one_limit_order_for_delivery() -> None:
    site = Site()
    assert await made(site)[1].place("t", ORDER) == "1644490272000"
    assert site.count(PLACE) == 1
    sent = json.loads(site.seen[-1].content, parse_float=Decimal)
    assert sent == {
        "instrument_token": "NSE_EQ|INE839G01010",
        "transaction_type": "BUY",
        "quantity": 3,
        "order_type": "LIMIT",
        "price": Decimal("171.05"),
        "product": "D",
        "validity": "DAY",
        "tag": "abc12345",
        "disclosed_quantity": 0,
        "trigger_price": 0,
        "is_amo": False,
        "slice": False,
    }


@pytest.mark.parametrize(
    "lost",
    [
        httpx.ReadTimeout("slow"),
        httpx.RemoteProtocolError("cut"),
        httpx.Response(500, json=failure("UDAPI100050")),
        httpx.Response(408),
        httpx.Response(400, json=failure("UDAPI100500")),
        httpx.Response(200, text="<html>"),
        httpx.Response(200),
        {"status": "success", "data": {}},
        {"status": "success", "data": {"order_ids": []}},
    ],
)
async def test_an_order_with_no_clear_answer_is_unknown_and_sent_once(lost: Any) -> None:
    site = Site()
    site.answers[PLACE] = lost
    with pytest.raises(OutcomeUnknown):
        await made(site)[1].place("t", ORDER)
    assert site.count(PLACE) == 1


async def test_a_refused_order_says_why() -> None:
    site = Site()
    site.answers[PLACE] = httpx.Response(400, json=failure("UDAPI100036", "Bad price"))
    with pytest.raises(Rejected, match="Bad price"):
        await made(site)[1].place("t", ORDER)
    site.answers[PLACE] = httpx.Response(403, json=failure("UDAPI1154"))
    with pytest.raises(Rejected, match="static IP"):
        await made(site)[1].place("t", ORDER)
    site.answers[CANCEL] = {"status": "error"}
    with pytest.raises(Rejected):
        await made(site)[1].cancel("t", "7")


async def test_cancel() -> None:
    site = Site()
    await made(site)[1].cancel("t", "1644490272000")
    assert dict(site.seen[0].url.params) == {"order_id": "1644490272000"}


@pytest.mark.parametrize("wrapped", [True, False])
async def test_the_book_and_find(wrapped: bool) -> None:
    site = Site()
    if wrapped:
        site.answers[BOOK] = {"status": "success", "data": site.answers[BOOK]}
    trader = made(site)[1]
    first, second = await trader.orders("t")
    assert (first.symbol, first.status, first.price) == ("SBIN", "filled", Decimal("571.0"))
    assert first.client_order_id is None and second.status == "open"
    found = await trader.find("t", "abc12345")
    assert found is not None and found.order_id == "2"
    assert await trader.find("t", "other123") is None


async def test_find_does_not_take_a_fault_for_none() -> None:
    site = Site()
    site.answers[BOOK] = httpx.Response(503)
    with pytest.raises(BrokerError):
        await made(site)[1].find("t", "abc12345")


async def test_an_unknown_status_is_not_guessed() -> None:
    site = Site()
    site.answers[BOOK] = [BOOK_ROW | {"status": "brand new"}]
    [order] = await made(site)[1].orders("t")
    assert (order.status, order.broker_status) == ("unknown", "brand new")


async def test_the_list_is_fetched_once_a_day() -> None:
    site, now = Site(), datetime(2026, 12, 24, 5, tzinfo=UTC)
    trader = made(site, lambda: now)[1]
    await asyncio.gather(trader.place("t", ORDER), trader.place("t", ORDER))
    assert site.count(LIST) == 1
    now += timedelta(days=1)
    await trader.place("t", ORDER)
    assert site.count(LIST) == 2


BOND = LISTED | {"instrument_type": "N1", "instrument_key": "NSE_EQ|INE839G07010"}


@pytest.mark.parametrize(
    "rows",
    [
        [BOND],
        [LISTED | {"segment": "NSE_FO"}],
        [LISTED, LISTED | {"instrument_key": "NSE_EQ|INE000A01010"}],
        [LISTED | {"trading_symbol": "OTHER"}],
        [{"trading_symbol": 1}],
        [],
    ],
)
async def test_a_share_that_is_not_plainly_listed_is_not_ordered(rows: Any) -> None:
    site = Site()
    site.answers[LIST] = gzip.compress(json.dumps(rows).encode())
    with pytest.raises(BrokerError, match="nothing was sent"):
        await made(site)[1].place("t", ORDER)
    assert site.count(PLACE) == 0


async def test_a_bond_beside_the_share_is_passed_over() -> None:
    site = Site()
    site.answers[LIST] = json.dumps([BOND, LISTED]).encode()  # a server may unpack it for us
    await made(site)[1].place("t", ORDER)
    assert json.loads(site.seen[-1].content)["instrument_token"] == LISTED["instrument_key"]


@pytest.mark.parametrize(
    "broken",
    [
        httpx.Response(404),
        httpx.ConnectError("down"),
        b"not json",
        gzip.compress(b"[]" * 99)[:20],
        b"\x1f\x8bjunk",
    ],
)
async def test_nothing_is_sent_without_the_list(broken: Any) -> None:
    site = Site()
    site.answers[LIST] = broken
    with pytest.raises(BrokerError, match="list of shares"):
        await made(site)[1].place("t", ORDER)
    assert site.count(PLACE) == 0


async def test_a_list_that_never_ends_is_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("harness.brokers.upstox._LIST_MOST_BYTES", 10)
    client = new_client(httpx.MockTransport(lambda _: httpx.Response(200, content=b"x" * 11)))
    names = SymbolList(
        "X", "https://x.test/", lambda _: {"A": "1"}, client, lambda: datetime.now(UTC)
    )
    with pytest.raises(BrokerError):
        await names.find("A")


async def test_other_work_goes_on_while_a_large_list_is_read() -> None:
    many = [LISTED | {"trading_symbol": f"S{i}", "segment": "NSE_FO"} for i in range(150_000)]
    data = gzip.compress(json.dumps([*many, LISTED]).encode(), 1)
    del many
    clock, longest = asyncio.get_running_loop().time, 0.0
    start = clock()
    reading = asyncio.create_task(asyncio.to_thread(_instrument_keys, "NSE", data))
    while not reading.done():
        before = clock()
        await asyncio.sleep(0.001)
        longest = max(longest, clock() - before)
    assert await reading == {"JOCIL": LISTED["instrument_key"]}
    # Decoding it in one call would stop the event loop for about half of the time.
    assert longest < (clock() - start) / 3


async def test_a_us_order_is_refused_here() -> None:
    site = Site()
    with pytest.raises(Rejected):
        await made(site)[1].place("t", ORDER.model_copy(update={"exchange": "US"}))
    assert not site.seen
