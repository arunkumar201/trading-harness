from __future__ import annotations

import asyncio
import base64
import json
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from harness.brokers.dhan import Dhan, DhanTrader, connectors
from harness.brokers.errors import BrokerError, LoginEnded, OutcomeUnknown, Rejected
from harness.brokers.testing import assert_broker_contract
from harness.brokers.trading import LiveOrder
from harness.brokers.wire import new_client

KEYS = {"client_id": "1000000132", "access_token": "tok-1"}
TOKEN = "1000000132:tok-1"
NOW = datetime(2026, 12, 24, 5, tzinfo=UTC)
ORDER = LiveOrder(
    symbol="IDEA",
    exchange="NSE",
    side="SELL",
    quantity=2,
    price=Decimal("12.95"),
    client_order_id="abc12345",
)

HOLDING = {
    "exchange": "ALL",
    "tradingSymbol": "IDEA",
    "securityId": "14366",
    "isin": "INE669E01016",
    "totalQty": 10,
    "dpQty": 10,
    "avgCostPrice": 12.97,
    "lastTradedPrice": 13.1,
}
POSITION = {
    "tradingSymbol": "IDEA",
    "positionType": "LONG",
    "exchangeSegment": "NSE_EQ",
    "costPrice": 12.97,
    "netQty": 1,
    "unrealizedProfit": 0.03,
}
FUNDS = {"dhanClientId": "1000000132", "availabelBalance": 25000.0, "withdrawableBalance": 24987.03}
BOOK_ROW = {
    "orderId": "112111182198",
    "correlationId": "abc12345",
    "orderStatus": "PART_TRADED",
    "transactionType": "BUY",
    "exchangeSegment": "NSE_EQ",
    "tradingSymbol": "IDEA",
    "quantity": 5,
    "price": 12.9,
    "filledQty": 1,
}
HEADER = (
    "SEM_EXM_EXCH_ID,SEM_SEGMENT,SEM_SMST_SECURITY_ID,SEM_INSTRUMENT_NAME,SEM_TRADING_SYMBOL,"
    "SEM_CUSTOM_SYMBOL,SEM_SERIES"
)
SHARE = 'NSE,E,14366,EQUITY,IDEA,"Vodafone, Idea",EQ'

LIST = "GET images.dhan.co/api-data/api-scrip-master.csv"
HOSTS = {"dhan": "api.dhan.co", "dhan-sandbox": "sandbox.dhan.co"}
IDS = list(HOSTS)


def failure(code: str, words: str = "Broker words") -> dict[str, str]:
    return {"errorType": "X", "errorCode": code, "errorMessage": words}


class Site:
    """Dhan, as its documents show it. Paths are the same at the sandbox."""

    def __init__(self) -> None:
        self.answers: dict[str, Any] = {
            "GET /v2/holdings": [HOLDING, HOLDING | {"totalQty": 0}],
            "GET /v2/positions": [POSITION, POSITION | {"exchangeSegment": "NSE_FNO"}],
            "GET /v2/fundlimit": FUNDS,
            "GET /v2/orders": [BOOK_ROW],
            "POST /v2/orders": {"orderId": "112111182198", "orderStatus": "PENDING"},
            "DELETE /v2/orders/112111182198": httpx.Response(202, json={"orderId": "1"}),
            LIST: "\n".join((HEADER, SHARE)).encode(),
        }
        self.seen: list[httpx.Request] = []

    def name(self, request: httpx.Request) -> str:
        host = "" if request.url.host in HOSTS.values() else request.url.host
        return f"{request.method} {host}{request.url.path}"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        answer = self.answers[self.name(request)]
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, httpx.Response):
            return answer
        if isinstance(answer, bytes):
            return httpx.Response(200, content=answer)
        return httpx.Response(200, json=answer)

    def count(self, name: str) -> int:
        return Counter(map(self.name, self.seen))[name]


def made(
    site: Callable[..., Any], id: str = "dhan", now: Callable[[], datetime] = lambda: NOW
) -> tuple[Dhan, DhanTrader]:
    brokers, traders = connectors(new_client(httpx.MockTransport(site)), now)
    [broker] = [b for b in brokers if b.id == id]
    [trader] = [t for t in traders if t.id == id]
    assert isinstance(broker, Dhan) and isinstance(trader, DhanTrader)
    assert broker.demo == trader.demo == (id == "dhan-sandbox")
    return broker, trader


def jwt(claims: Any) -> str:
    part = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"head.{part}.sign"


@pytest.mark.parametrize("id", IDS)
async def test_it_checks_the_token_and_reads(id: str) -> None:
    site = Site()
    broker, _ = made(site, id, lambda: datetime.now(UTC))
    assert broker.login_url("s", KEYS) is None
    seen = await assert_broker_contract(broker, "", KEYS)

    [held] = seen.holdings
    assert (held.symbol, held.market, held.quantity) == ("IDEA", "NSE", 10)
    assert (held.value, held.profit) == (Decimal("131.00"), Decimal("1.30"))
    [position] = seen.positions
    assert (position.average_price, position.last_price) == (Decimal("12.97"), None)
    assert [(c.currency, c.amount) for c in seen.cash] == [("INR", Decimal("25000.0"))]

    assert {r.url.host for r in site.seen} == {HOSTS[id]}
    assert {r.headers["access-token"] for r in site.seen} == {"tok-1"}
    assert site.count(LIST) == 0  # reading never needs the big list


async def test_the_login_lasts_a_day_or_as_long_as_the_token_says() -> None:
    broker, _ = made(Site())
    session = await broker.exchange("", KEYS)
    assert (session.account_label, session.expires_at) == ("1000000132", NOW + timedelta(days=1))
    for odd in (jwt({}), jwt([]), jwt({"exp": 10**30}), "a.!.c", "a.b"):
        assert (await broker.exchange("", KEYS | {"access_token": odd})).expires_at == (
            NOW + timedelta(days=1)
        )
    soon = NOW + timedelta(hours=2)
    session = await broker.exchange(
        "", KEYS | {"access_token": jwt({"exp": int(soon.timestamp())})}
    )
    assert session.expires_at == soon


async def test_a_token_that_already_ran_out() -> None:
    site = Site()
    old = jwt({"exp": int(NOW.timestamp())})
    with pytest.raises(LoginEnded):
        await made(site)[0].exchange("", KEYS | {"access_token": old})
    assert not site.seen


async def test_a_token_of_another_client() -> None:
    with pytest.raises(BrokerError, match="another Dhan client"):
        await made(Site())[0].exchange("", KEYS | {"client_id": "1000000999"})


@pytest.mark.parametrize(
    "keys", [KEYS | {"access_token": "two words"}, KEYS | {"client_id": "a:b"}]
)
async def test_keys_that_were_not_copied_well(keys: dict[str, str]) -> None:
    site = Site()
    with pytest.raises(BrokerError, match="Copy the"):
        await made(site)[0].exchange("", keys)
    assert not site.seen


async def test_reads_run_at_the_same_time() -> None:
    site, together = Site(), asyncio.Barrier(3)

    async def slow(request: httpx.Request) -> httpx.Response:
        async with asyncio.timeout(2):
            await together.wait()
        return site(request)

    assert (await made(slow)[0].portfolio(TOKEN)).holdings


async def test_no_holdings_told_as_an_error() -> None:
    site = Site()
    site.answers["GET /v2/holdings"] = httpx.Response(400, json=failure("DH-907"))
    assert (await made(site)[0].portfolio(TOKEN)).holdings == []


@pytest.mark.parametrize("status", [400, 401])
async def test_an_expired_token(status: int) -> None:
    site = Site()
    ended = httpx.Response(status, json=failure("DH-901"))
    site.answers |= {"GET /v2/fundlimit": ended, "POST /v2/orders": ended}
    broker, trader = made(site)
    with pytest.raises(LoginEnded):
        await broker.exchange("", KEYS)
    with pytest.raises(LoginEnded):
        await broker.portfolio(TOKEN)
    with pytest.raises(LoginEnded):
        await trader.place(TOKEN, ORDER)


@pytest.mark.parametrize("bad", [{}, [{"totalQty": 1}], [HOLDING | {"avgCostPrice": None}], [1]])
async def test_a_malformed_answer(bad: Any) -> None:
    site = Site()
    site.answers["GET /v2/holdings"] = bad
    with pytest.raises(BrokerError, match="can't be read"):
        await made(site)[0].portfolio(TOKEN)


@pytest.mark.parametrize("id", IDS)
@pytest.mark.parametrize(
    ("method", "path"),
    [("POST", "/orders"), ("DELETE", "/orders/1"), ("PUT", "/orders/1"), ("GET", "/orders")],
)
async def test_the_reading_side_cannot_reach_an_order(id: str, method: str, path: str) -> None:
    site = Site()
    with pytest.raises(RuntimeError, match="may not send"):
        await made(site, id)[0]._wire.request(method, path)
    assert not site.seen


@pytest.mark.parametrize("id", IDS)
async def test_place_sends_one_limit_order_for_delivery(id: str) -> None:
    site = Site()
    assert await made(site, id)[1].place(TOKEN, ORDER) == "112111182198"
    assert site.count("POST /v2/orders") == 1
    request = site.seen[-1]
    assert (request.url.host, request.headers["access-token"]) == (HOSTS[id], "tok-1")
    assert json.loads(request.content, parse_float=Decimal) == {
        "dhanClientId": "1000000132",
        "correlationId": "abc12345",
        "transactionType": "SELL",
        "exchangeSegment": "NSE_EQ",
        "productType": "CNC",
        "orderType": "LIMIT",
        "validity": "DAY",
        "securityId": "14366",
        "quantity": 2,
        "disclosedQuantity": 0,
        "price": Decimal("12.95"),
        "triggerPrice": 0,
        "afterMarketOrder": False,
    }


@pytest.mark.parametrize(
    "lost",
    [
        httpx.ReadTimeout("slow"),
        httpx.Response(500, json=failure("DH-905")),
        httpx.Response(408),
        httpx.Response(400, json=failure("DH-909")),
        httpx.Response(200, text="<html>"),
        httpx.Response(200),
        {"orderStatus": "PENDING"},
        {"orderId": ""},
    ],
)
async def test_an_order_with_no_clear_answer_is_unknown_and_sent_once(lost: Any) -> None:
    site = Site()
    site.answers["POST /v2/orders"] = lost
    with pytest.raises(OutcomeUnknown):
        await made(site)[1].place(TOKEN, ORDER)
    assert site.count("POST /v2/orders") == 1


@pytest.mark.parametrize(
    ("answer", "words"),
    [
        (httpx.Response(400, json=failure("DH-906", "Bad price")), "Bad price"),
        (httpx.Response(400, json=failure("DH-905", "Invalid IP")), "static IP"),
        ({"orderId": "1", "orderStatus": "REJECTED"}, "rejected"),
        (httpx.Response(429, json=failure("DH-904")), "too many"),
    ],
)
async def test_a_refused_order_says_why(answer: Any, words: str) -> None:
    site = Site()
    site.answers["POST /v2/orders"] = answer
    with pytest.raises(Rejected, match=words):
        await made(site)[1].place(TOKEN, ORDER)


async def test_cancel() -> None:
    site = Site()
    await made(site)[1].cancel(TOKEN, "112111182198")
    assert site.count("DELETE /v2/orders/112111182198") == 1


async def test_the_book_and_find() -> None:
    trader = made(Site())[1]
    order = await trader.find(TOKEN, "abc12345")
    assert order is not None
    assert (order.status, order.filled_quantity, order.price) == ("open", 1, Decimal("12.9"))
    assert await trader.find(TOKEN, "other123") is None


async def test_find_does_not_take_a_fault_for_none() -> None:
    site = Site()
    site.answers["GET /v2/orders"] = httpx.Response(400, json=failure("DH-907"))
    with pytest.raises(BrokerError):
        await made(site)[1].find(TOKEN, "abc12345")


@pytest.mark.parametrize(
    "rows",
    [
        [HEADER, SHARE.replace(",EQ", ",N1")],
        [HEADER, SHARE.replace(",E,", ",D,")],
        [HEADER, SHARE.replace("NSE", "BSE")],
        [HEADER, SHARE, SHARE.replace("14366", "99")],
        [HEADER, "NSE,E"],
        [HEADER.replace("SEM_SMST_SECURITY_ID", "ID"), SHARE],
        ["<html>"],
        [],
    ],
)
async def test_a_share_that_is_not_plainly_listed_is_not_ordered(rows: list[str]) -> None:
    site = Site()
    site.answers[LIST] = "\n".join(rows).encode()
    with pytest.raises(BrokerError, match="nothing was sent"):
        await made(site)[1].place(TOKEN, ORDER)
    assert site.count("POST /v2/orders") == 0


async def test_live_and_sandbox_share_one_list_a_day() -> None:
    site = Site()
    _, traders = connectors(new_client(httpx.MockTransport(site)), lambda: NOW)
    for trader in traders:
        await trader.place(TOKEN, ORDER)
    assert site.count(LIST) == 1
