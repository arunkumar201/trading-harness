from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs, parse_qsl, urlsplit

import httpx
import pytest
from harness.brokers.errors import BrokerError, LoginEnded, OutcomeUnknown, Rejected
from harness.brokers.testing import assert_broker_contract
from harness.brokers.trading import LiveOrder
from harness.brokers.wire import new_client
from harness.brokers.zerodha import Zerodha, ZerodhaTrader, connectors

KEYS = {"api_key": "key123", "api_secret": "secret456"}
TOKEN = "key123:access789"
ORDER = LiveOrder(
    symbol="M&M",
    exchange="NSE",
    side="BUY",
    quantity=3,
    price=Decimal("1500.50"),
    client_order_id="abcdefgh12345678",
)

LOGIN = """{"status":"success","data":{"user_type":"individual","user_id":"XX0000",
 "api_key":"key123","access_token":"access789","refresh_token":"","meta":{}}}"""
HOLDINGS = """{"status":"success","data":[{"tradingsymbol":"AARON","exchange":"NSE",
 "instrument_token":263681,"isin":"INE721Z01010","product":"CNC","price":0,"quantity":1,
 "used_quantity":0,"t1_quantity":2,"realised_quantity":1,"average_price":161,"last_price":352.95,
 "close_price":352.35,"pnl":191.95,"day_change":0.5999999999999659}]}"""
POSITION = """{"tradingsymbol":"%s","exchange":"%s","product":"NRML","quantity":%d,
 "overnight_quantity":0,"multiplier":%d,"average_price":161.05,"close_price":0,
 "last_price":162.05,"value":-161050,"pnl":2.10,"m2m":0}"""
POSITIONS = (
    '{"status":"success","data":{"net":['
    + POSITION % ("LEADMINI17DECFUT", "MCX", 1, 1000)
    + ","
    + POSITION % ("INFY", "NSE", -2, 1)
    + ","
    + POSITION % ("TCS", "NSE", 0, 1)
    + '],"day":[]}}'
)
MARGINS = """{"status":"success","data":{"equity":{"enabled":true,"net":99725.05000000002,
 "available":{"adhoc_margin":0,"cash":245431.6,"live_balance":99725.05000000002},
 "utilised":{"debits":145706.55}}}}"""
DONE = '{"status":"success","data":{"order_id":"151220000000000"}}'
READS = {
    "POST /session/token": LOGIN,
    "DELETE /session/token": '{"status":"success","data":true}',
    "GET /portfolio/holdings": HOLDINGS,
    "GET /portfolio/positions": POSITIONS,
    "GET /user/margins": MARGINS,
}


def book_row(**changes: Any) -> dict[str, Any]:
    return {
        "order_id": "1953367517686685697",
        "status": "COMPLETE",
        "variety": "regular",
        "exchange": "NSE",
        "tradingsymbol": "M&M",
        "transaction_type": "BUY",
        "quantity": 3,
        "price": 1500.5,
        "filled_quantity": 3,
        "tag": None,
        "tags": None,
        **changes,
    }


def book(*rows: dict[str, Any]) -> str:
    return json.dumps({"status": "success", "data": rows})


def failure(kind: str, message: str = "No.") -> str:
    return json.dumps({"status": "error", "message": message, "error_type": kind})


class Kite:
    """Stands in for the broker, and keeps what it was sent."""

    def __init__(self, answers: dict[str, str], status: int = 200) -> None:
        self.sent: list[httpx.Request] = []
        self.client = new_client(httpx.MockTransport(self._answer))
        self._answers, self._status = answers, status

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(request)
        assert request.url.host == "api.kite.trade"
        return httpx.Response(
            self._status, text=self._answers[f"{request.method} {request.url.path}"]
        )


def reader(kite: Kite, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> Zerodha:
    return Zerodha(kite.client, clock)


async def test_it_logs_in_reads_and_logs_out() -> None:
    kite = Kite(READS)
    [broker], [trader] = connectors(kite.client, lambda: datetime.now(UTC))
    portfolio = await assert_broker_contract(broker, "request1", KEYS)

    login, *reads, logout = kite.sent
    form = dict(parse_qsl(login.content.decode()))
    assert form == {
        "api_key": "key123",
        "request_token": "request1",
        "checksum": hashlib.sha256(b"key123request1secret456").hexdigest(),
    }
    assert {r.url.path for r in reads} == {
        "/portfolio/holdings",
        "/portfolio/positions",
        "/user/margins",
    }
    assert all(r.headers["X-Kite-Version"] == "3" for r in kite.sent)
    assert all(r.headers["Authorization"] == f"token {TOKEN}" for r in reads)
    assert dict(logout.url.params) == {"api_key": "key123", "access_token": "access789"}

    [held] = portfolio.holdings
    assert (held.symbol, held.market, held.quantity) == ("AARON", "NSE", 3)  # settled and T+1
    assert (held.last_price, held.value) == (Decimal("352.95"), Decimal("1058.85"))
    [position] = portfolio.positions  # neither the commodity future nor the closed one
    assert (position.symbol, position.quantity) == ("INFY", -2)
    assert (position.value, position.profit) == (Decimal("-324.10"), Decimal("2.10"))
    assert [(c.currency, c.amount) for c in portfolio.cash] == [("INR", Decimal("245431.6"))]
    assert (broker.id, broker.demo, broker.sample) == (trader.id, False, False)


async def test_the_session_holds_both_keys_and_ends_at_six_in_india() -> None:
    now = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)
    session = await reader(Kite(READS), lambda: now).exchange("request1", KEYS)
    assert session.token.get_secret_value() == TOKEN
    assert session.account_label == "XX0000"
    assert session.expires_at == datetime(2026, 12, 25, 0, 30, tzinfo=UTC)


def test_the_login_page_carries_the_state() -> None:
    url = urlsplit(reader(Kite({})).login_url("a&b=c", KEYS) or "")
    assert (url.hostname, url.path) == ("kite.zerodha.com", "/connect/login")
    query = parse_qs(url.query)
    assert (query["v"], query["api_key"]) == (["3"], ["key123"])
    assert parse_qs(query["redirect_params"][0]) == {"state": ["a&b=c"]}
    assert "secret456" not in url.query


@pytest.mark.parametrize(
    ("code", "keys"), [("", KEYS), ("request1", {}), ("request1", {**KEYS, "api_key": "a\nb"})]
)
async def test_a_login_with_a_part_missing_is_never_sent(code: str, keys: dict[str, str]) -> None:
    kite = Kite(READS)
    with pytest.raises(BrokerError):
        await reader(kite).exchange(code, keys)
    assert not kite.sent


@pytest.mark.parametrize(
    ("method", "path"),
    [("POST", "/orders/regular"), ("DELETE", "/orders/regular/1"), ("GET", "/orders")],
)
async def test_the_reading_connection_refuses_orders(method: str, path: str) -> None:
    kite = Kite({})
    with pytest.raises(RuntimeError, match="may not send"):
        await reader(kite)._wire.request(method, path)
    assert not kite.sent


async def test_an_ended_token_asks_for_a_new_login() -> None:
    kite = Kite(dict.fromkeys(READS, failure("TokenException", "Token is invalid.")), 403)
    with pytest.raises(LoginEnded, match="Token is invalid"):
        await reader(kite).portfolio(TOKEN)
    await reader(kite).logout(TOKEN)  # over already, so nothing to complain about


async def test_a_missing_permission_is_not_an_ended_login() -> None:
    kite = Kite({"GET /orders": failure("PermissionException")}, 403)
    with pytest.raises(Rejected):
        await ZerodhaTrader(kite.client).orders(TOKEN)


@pytest.mark.parametrize("bad", ["{}", "[]", "null", '{"status":"success","data":{"net":[{}]}}'])
async def test_a_malformed_answer_is_a_broker_error(bad: str) -> None:
    for path in ("GET /portfolio/holdings", "GET /portfolio/positions", "GET /user/margins"):
        with pytest.raises(BrokerError, match="can't be read"):
            await reader(Kite({**READS, path: bad})).portfolio(TOKEN)


async def test_a_login_that_cannot_be_read_does_not_show_the_token() -> None:
    bad = '{"status":"success","data":{"access_token":"access789"}}'
    with pytest.raises(BrokerError) as caught:
        await reader(Kite({"POST /session/token": bad})).exchange("request1", KEYS)
    assert caught.value.__cause__ is None
    assert "access789" not in str(caught.value)


async def test_it_places_a_day_limit_order_for_delivery() -> None:
    kite = Kite({"POST /orders/regular": DONE})
    assert await ZerodhaTrader(kite.client).place(TOKEN, ORDER) == "151220000000000"
    [sent] = kite.sent
    assert sent.headers["Authorization"] == f"token {TOKEN}"
    assert sent.headers["X-Kite-Version"] == "3"
    assert dict(parse_qsl(sent.content.decode())) == {
        "tradingsymbol": "M&M",
        "exchange": "NSE",
        "transaction_type": "BUY",
        "order_type": "LIMIT",
        "quantity": "3",
        "product": "CNC",
        "validity": "DAY",
        "price": "1500.50",
        "tag": "abcdefgh12345678",
    }


async def test_an_exchange_abroad_is_refused_before_sending() -> None:
    kite = Kite({})
    with pytest.raises(Rejected):
        await ZerodhaTrader(kite.client).place(TOKEN, ORDER.model_copy(update={"exchange": "US"}))
    assert not kite.sent


async def test_a_rejected_order_says_why() -> None:
    kite = Kite({"POST /orders/regular": failure("MarginException", "Insufficient funds.")}, 400)
    with pytest.raises(Rejected, match="Insufficient funds"):
        await ZerodhaTrader(kite.client).place(TOKEN, ORDER)
    assert len(kite.sent) == 1


@pytest.mark.parametrize(
    ("status", "answer"),
    [
        (500, failure("OrderException")),
        (503, failure("NetworkException")),
        (502, "<html>"),
        (200, '{"status":"success","data":{}}'),
        (200, "<html>"),
    ],
)
async def test_an_unclear_answer_to_an_order_is_unknown_and_sent_once(
    status: int, answer: str
) -> None:
    kite = Kite({"POST /orders/regular": answer, "DELETE /orders/regular/1": answer}, status)
    trader = ZerodhaTrader(kite.client)
    with pytest.raises(OutcomeUnknown):
        await trader.place(TOKEN, ORDER)
    assert len(kite.sent) == 1
    with pytest.raises(OutcomeUnknown):
        await trader.cancel(TOKEN, "1")
    assert len(kite.sent) == 2


async def test_a_lost_answer_to_an_order_is_unknown_and_sent_once() -> None:
    sent = []

    def lost(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        raise httpx.ReadTimeout("lost", request=request)

    with pytest.raises(OutcomeUnknown):
        await ZerodhaTrader(new_client(httpx.MockTransport(lost))).place(TOKEN, ORDER)
    assert len(sent) == 1


async def test_it_cancels_an_order() -> None:
    kite = Kite({"DELETE /orders/regular/151220000000000": DONE})
    await ZerodhaTrader(kite.client).cancel(TOKEN, "151220000000000")
    assert len(kite.sent) == 1


async def test_it_reads_the_order_book() -> None:
    words = ["COMPLETE", "OPEN", "TRIGGER PENDING", "CANCELLED", "REJECTED", "SOMETHING NEW"]
    kite = Kite({"GET /orders": book(*(book_row(status=word) for word in words))})
    orders = await ZerodhaTrader(kite.client).orders(TOKEN)
    assert [o.status for o in orders] == [
        "filled",
        "open",
        "open",
        "cancelled",
        "rejected",
        "unknown",
    ]
    assert [o.broker_status for o in orders] == words
    assert (orders[0].price, orders[0].filled_quantity) == (Decimal("1500.5"), 3)


async def test_it_finds_an_order_by_its_tag() -> None:
    mine = ORDER.client_order_id
    other = book_row(order_id="1", tag="someoneelse")
    for row in (book_row(tag=mine), book_row(tags=["autoslice", mine])):
        trader = ZerodhaTrader(Kite({"GET /orders": book(other, row)}).client)
        found = await trader.find(TOKEN, mine)
        assert found is not None
        assert (found.order_id, found.client_order_id) == (row["order_id"], mine)
    trader = ZerodhaTrader(Kite({"GET /orders": book(other)}).client)
    assert await trader.find(TOKEN, mine) is None
