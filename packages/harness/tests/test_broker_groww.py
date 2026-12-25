from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest
from harness.brokers.errors import BrokerError, LoginEnded, OutcomeUnknown, Rejected
from harness.brokers.groww import Groww, GrowwTrader, connectors
from harness.brokers.testing import assert_broker_contract
from harness.brokers.trading import LiveOrder
from harness.brokers.wire import new_client

KEYS = {"api_key": "eyJ.key-1", "api_secret": "s3cret&"}
TOKEN = "eyJ.token"
REFERENCE = "abcdefgh12345678"
ORDER_ID = "GMK39038RDT490CCVRO"
ORDER = LiveOrder(
    symbol="WIPRO",
    exchange="NSE",
    side="BUY",
    quantity=100,
    price=Decimal("250.05"),
    client_order_id=REFERENCE,
)

LOGIN = """{"token":"eyJ.token","tokenRefId":"ref-123","sessionName":"my-session",
 "expiry":"2024-07-01T12:34:56","isActive":true}"""
USER = """{"status":"SUCCESS","payload":{"vendor_user_id":"d86890d1-c60d-4ebd-9730-4f451670",
 "ucc":"924189","nse_enabled":true,"bse_enabled":true,"active_segments":["CASH","FNO"]}}"""
HOLDINGS = """{"status":"SUCCESS","payload":{"holdings":[{"isin":"INE545U01014",
 "trading_symbol":"RELIANCE","quantity":10,"average_price":100.10,"pledge_quantity":2,
 "groww_locked_quantity":1.5,"t1_quantity":3,"demat_free_quantity":5}]}}"""
POSITIONS = """{"status":"SUCCESS","payload":{"positions":[{"trading_symbol":"RELIANCE",
 "credit_quantity":10,"credit_price":12500,"debit_quantity":5,"debit_price":12000,"exchange":"NSE",
 "symbol_isin":"INE123A01016","quantity":15,"product":"CNC","net_price":12400,"realised_pnl":500},
 {"trading_symbol":"TCS","exchange":"NSE","quantity":0,"net_price":0}]}}"""
MARGINS = """{"status":"SUCCESS","payload":{"clear_cash":5000.55,"net_margin_used":35000,
 "equity_margin_details":{"cnc_balance_available":9000}}}"""
READS = {
    "POST /v1/token/api/access": LOGIN,
    "GET /v1/user/detail": USER,
    "GET /v1/holdings/user": HOLDINGS,
    "GET /v1/positions/user": POSITIONS,
    "GET /v1/margins/detail/user": MARGINS,
}


def success(**payload: Any) -> str:
    return json.dumps({"status": "SUCCESS", "payload": payload})


def failure(code: str, message: str = "No.") -> str:
    error = {"code": code, "message": message, "metadata": None}
    return json.dumps({"status": "FAILURE", "error": error})


def order(**changes: Any) -> dict[str, Any]:
    return {
        "groww_order_id": ORDER_ID,
        "trading_symbol": "WIPRO",
        "order_status": "OPEN",
        "remark": "Order placed successfully",
        "quantity": 100,
        "price": 250.05,
        "filled_quantity": 40,
        "validity": "DAY",
        "exchange": "NSE",
        "transaction_type": "BUY",
        "segment": "CASH",
        "order_reference_id": REFERENCE,
        **changes,
    }


def placed(status: str = "OPEN", remark: str = "Order placed successfully") -> str:
    return success(
        groww_order_id=ORDER_ID, order_status=status, order_reference_id=REFERENCE, remark=remark
    )


class Server:
    """Stands in for the broker, and keeps what it was sent."""

    def __init__(self, answers: dict[str, str], status: int = 200) -> None:
        self.sent: list[httpx.Request] = []
        self.client = new_client(httpx.MockTransport(self._answer))
        self._answers, self._status = answers, status

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(request)
        assert request.url.host == "api.groww.in"
        return httpx.Response(
            self._status, text=self._answers[f"{request.method} {request.url.path}"]
        )


def reader(server: Server, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> Groww:
    return Groww(server.client, clock)


async def test_it_logs_in_and_reads() -> None:
    server = Server(READS)
    [broker], [trader] = connectors(server.client, lambda: datetime.now(UTC))
    assert broker.login_url("state", KEYS) is None
    portfolio = await assert_broker_contract(broker, "", KEYS)

    _, *reads = server.sent
    assert {r.url.path for r in reads} == {path.split()[1] for path in READS} - {
        "/v1/token/api/access"
    }
    assert all(r.headers["Authorization"] == f"Bearer {TOKEN}" for r in reads)
    assert all(r.headers["X-API-VERSION"] == "1.0" for r in reads)
    assert all(r.headers["Accept"] == "application/json" for r in reads)

    [held] = portfolio.holdings
    assert (held.symbol, held.quantity, held.average_price) == ("RELIANCE", 10, Decimal("100.10"))
    assert (held.last_price, held.value, held.profit) == (None, None, None)
    [position] = portfolio.positions  # not the closed one
    assert (position.market, position.quantity, position.average_price) == ("NSE", 15, 12400)
    assert [(c.currency, c.amount) for c in portfolio.cash] == [("INR", Decimal("5000.55"))]
    assert (broker.id, broker.demo, broker.sample) == (trader.id, False, False)


async def test_the_login_is_signed_and_ends_at_six_in_india() -> None:
    now = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)
    server = Server(READS)
    session = await reader(server, lambda: now).exchange("ignored", KEYS)
    login = server.sent[0]
    timestamp = str(int(now.timestamp()))
    assert login.headers["Authorization"] == "Bearer eyJ.key-1"
    assert json.loads(login.content) == {
        "key_type": "approval",
        "checksum": hashlib.sha256(b"s3cret&" + timestamp.encode()).hexdigest(),
        "timestamp": timestamp,
    }
    assert session.token.get_secret_value() == TOKEN
    assert session.account_label == "924189"
    assert session.expires_at == datetime(2026, 12, 25, 0, 30, tzinfo=UTC)


async def test_a_key_not_approved_today_says_what_to_do() -> None:
    server = Server({"POST /v1/token/api/access": failure("GA005")}, 401)
    with pytest.raises(LoginEnded, match="Approve it for today"):
        await reader(server).exchange("", KEYS)


@pytest.mark.parametrize("keys", [{}, {**KEYS, "api_key": "a\nb"}, {**KEYS, "api_secret": " "}])
async def test_a_login_with_a_part_missing_is_never_sent(keys: dict[str, str]) -> None:
    server = Server(READS)
    with pytest.raises(BrokerError):
        await reader(server).exchange("", keys)
    assert not server.sent


@pytest.mark.parametrize(
    ("method", "path"),
    [("POST", "/order/create"), ("POST", "/order/cancel"), ("GET", "/order/list")],
)
async def test_the_reading_connection_refuses_orders(method: str, path: str) -> None:
    server = Server({})
    with pytest.raises(RuntimeError, match="may not send"):
        await reader(server)._wire.request(method, path)
    assert not server.sent


@pytest.mark.parametrize(
    ("status", "answer"), [(401, "{}"), (403, "<html>"), (400, failure("GA005"))]
)
async def test_an_ended_token_asks_for_a_new_login(status: int, answer: str) -> None:
    with pytest.raises(LoginEnded):
        await reader(Server(dict.fromkeys(READS, answer), status)).portfolio(TOKEN)


@pytest.mark.parametrize("bad", ["{}", "[]", "null", '{"status":"SUCCESS","payload":{}}'])
async def test_a_malformed_answer_is_a_broker_error(bad: str) -> None:
    for path in ("holdings/user", "positions/user", "margins/detail/user"):
        with pytest.raises(BrokerError, match="can't be read"):
            await reader(Server({**READS, f"GET /v1/{path}": bad})).portfolio(TOKEN)


async def test_it_places_a_day_limit_order_for_delivery() -> None:
    server = Server({"POST /v1/order/create": placed()})
    assert await GrowwTrader(server.client).place(TOKEN, ORDER) == ORDER_ID
    [sent] = server.sent
    assert sent.headers["Authorization"] == f"Bearer {TOKEN}"
    assert sent.headers["X-API-VERSION"] == "1.0"
    assert json.loads(sent.content, parse_float=Decimal) == {
        "trading_symbol": "WIPRO",
        "quantity": 100,
        "price": Decimal("250.05"),
        "validity": "DAY",
        "exchange": "NSE",
        "segment": "CASH",
        "product": "CNC",
        "order_type": "LIMIT",
        "transaction_type": "BUY",
        "order_reference_id": REFERENCE,
    }


async def test_an_exchange_abroad_is_refused_before_sending() -> None:
    server = Server({})
    with pytest.raises(Rejected):
        await GrowwTrader(server.client).place(TOKEN, ORDER.model_copy(update={"exchange": "US"}))
    assert not server.sent


@pytest.mark.parametrize(
    ("status", "answer"),
    [
        (400, failure("GA001", "Invalid trading symbol.")),
        (200, placed("REJECTED", "Invalid trading symbol.")),
    ],
)
async def test_a_rejected_order_says_why(status: int, answer: str) -> None:
    server = Server({"POST /v1/order/create": answer}, status)
    with pytest.raises(Rejected, match="Invalid trading symbol"):
        await GrowwTrader(server.client).place(TOKEN, ORDER)
    assert len(server.sent) == 1


@pytest.mark.parametrize(
    ("status", "answer"),
    [
        (400, failure("GA007")),  # an order with this id is there already
        (400, failure("GA000")),
        (500, failure("GA006")),
        (502, "<html>"),
        (200, success()),
        (200, "<html>"),
    ],
)
async def test_an_unclear_answer_to_an_order_is_unknown_and_sent_once(
    status: int, answer: str
) -> None:
    server = Server(
        dict.fromkeys(["POST /v1/order/create", "POST /v1/order/cancel"], answer), status
    )
    trader = GrowwTrader(server.client)
    with pytest.raises(OutcomeUnknown):
        await trader.place(TOKEN, ORDER)
    assert len(server.sent) == 1
    with pytest.raises(OutcomeUnknown):
        await trader.cancel(TOKEN, ORDER_ID)
    assert len(server.sent) == 2


async def test_a_lost_answer_to_an_order_is_unknown_and_sent_once() -> None:
    sent = []

    def lost(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        raise httpx.ReadTimeout("lost", request=request)

    with pytest.raises(OutcomeUnknown):
        await GrowwTrader(new_client(httpx.MockTransport(lost))).place(TOKEN, ORDER)
    assert len(sent) == 1


async def test_it_cancels_an_order() -> None:
    server = Server(
        {"POST /v1/order/cancel": success(groww_order_id=ORDER_ID, order_status="CANCELLED")}
    )
    await GrowwTrader(server.client).cancel(TOKEN, ORDER_ID)
    assert json.loads(server.sent[0].content) == {"segment": "CASH", "groww_order_id": ORDER_ID}


async def test_it_reads_every_page_of_orders() -> None:
    words = ["EXECUTED", "ACKED", "CANCELLED", "FAILED", "SOMETHING NEW"]
    rows = [order(groww_order_id=f"A{n}", order_status=words[n % 5]) for n in range(103)]
    pages = []

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.url.params["segment"] == "CASH"
        page = int(request.url.params["page"])
        pages.append(page)
        return httpx.Response(200, text=success(order_list=rows[page * 100 : (page + 1) * 100]))

    orders = await GrowwTrader(new_client(httpx.MockTransport(answer))).orders(TOKEN)
    assert pages == [0, 1]
    assert [o.order_id for o in orders] == [row["groww_order_id"] for row in rows]
    assert [o.status for o in orders[:5]] == ["filled", "open", "cancelled", "rejected", "unknown"]
    assert (orders[0].price, orders[0].filled_quantity) == (Decimal("250.05"), 40)


async def test_it_finds_an_order_by_its_reference() -> None:
    lookup, detail = (
        f"GET /v1/order/status/reference/{REFERENCE}",
        f"GET /v1/order/detail/{ORDER_ID}",
    )
    server = Server({lookup: placed(), detail: success(**order())})
    found = await GrowwTrader(server.client).find(TOKEN, REFERENCE)
    assert found is not None
    assert (found.order_id, found.client_order_id, found.symbol) == (ORDER_ID, REFERENCE, "WIPRO")
    assert all(r.url.params["segment"] == "CASH" for r in server.sent)

    other = success(**order(order_reference_id="another123"))
    with pytest.raises(BrokerError, match="another order"):
        await GrowwTrader(Server({lookup: placed(), detail: other}).client).find(TOKEN, REFERENCE)


async def test_only_groww_saying_not_found_means_there_is_no_order() -> None:
    lookup = f"GET /v1/order/status/reference/{REFERENCE}"
    trader = GrowwTrader(Server({lookup: failure("GA004")}, 404).client)
    assert await trader.find(TOKEN, REFERENCE) is None
    with pytest.raises(BrokerError):
        await GrowwTrader(Server({lookup: "<html>"}, 404).client).find(TOKEN, REFERENCE)
