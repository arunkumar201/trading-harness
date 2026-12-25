"""Alpaca, with the sample answers from its documentation. Nothing here reaches the internet."""

from __future__ import annotations

import asyncio
import json
import runpy
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import harness.brokers
import httpx
import pytest
from harness.brokers import Broker
from harness.brokers.alpaca import connectors
from harness.brokers.errors import BrokerError, LoginEnded, OutcomeUnknown, Rejected
from harness.brokers.testing import assert_broker_contract
from harness.brokers.trading import LiveOrder, Trader
from harness.brokers.wire import new_client

KEYS = {"api_key": "PKTEST", "api_secret": "s3cret/+"}
TOKEN = "PKTEST:s3cret/+"
CLIENT_ID = "abcd1234efgh"
ACCOUNT = {
    "id": "1d9eed04-be39-4e01-9b84-a48ac5bbafcf",
    "account_number": "PALPACA_123",
    "status": "ACTIVE",
    "currency": "USD",
    "cash": "122086.5",
    "equity": "123346.11",
    "buying_power": "245432.61",
    "multiplier": "2",
}
POSITION = {
    "asset_class": "us_equity",
    "avg_entry_price": "100.0",
    "cost_basis": "500.0",
    "current_price": "120.0",
    "exchange": "NASDAQ",
    "market_value": "600.0",
    "qty": "5",
    "qty_available": "4",
    "side": "long",
    "symbol": "AAPL",
    "unrealized_pl": "100.0",
}
ORDER = {
    "id": "7b08df51-c1ac-453c-99f9-323a5f075f0d",
    "client_order_id": CLIENT_ID,
    "symbol": "AAPL",
    "asset_class": "us_equity",
    "side": "buy",
    "type": "limit",
    "time_in_force": "day",
    "qty": "2",
    "notional": None,
    "limit_price": "150",
    "filled_qty": "0",
    "status": "accepted",
}
TO_PLACE = LiveOrder(
    symbol="AAPL",
    exchange="US",
    side="BUY",
    quantity=2,
    price=Decimal("150.10"),
    client_order_id=CLIENT_ID,
)
SAME_ID = (422, {"code": 40010001, "message": "client_order_id must be unique"})
NOT_FOUND = (404, {"code": 40410000, "message": "order not found"})

Answer = tuple[int, Any] | type[httpx.HTTPError]


class Alpaca:
    """Stands in for the broker: one answer for each request, and a record of what was sent."""

    def __init__(self, **changed: Answer) -> None:
        self.sent: list[httpx.Request] = []
        self.answers: dict[str, Answer] = {
            "GET /v2/account": (200, ACCOUNT),
            "GET /v2/positions": (200, [POSITION]),
            "POST /v2/orders": (200, ORDER),
            "GET /v2/orders": (200, [ORDER]),
            "GET /v2/orders:by_client_order_id": (200, ORDER),
            f"DELETE /v2/orders/{ORDER['id']}": (204, None),
        }
        short = {
            "account": "GET /v2/account",
            "positions": "GET /v2/positions",
            "place": "POST /v2/orders",
            "orders": "GET /v2/orders",
            "find": "GET /v2/orders:by_client_order_id",
            "cancel": f"DELETE /v2/orders/{ORDER['id']}",
        }
        self.answers.update({short[name]: answer for name, answer in changed.items()})
        self.client = new_client(httpx.MockTransport(self._answer))

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(request)
        answer = self.answers[f"{request.method} {request.url.path}"]
        if isinstance(answer, type):
            raise answer("lost", request=request)
        status, body = answer
        return httpx.Response(status, content=b"" if body is None else json.dumps(body).encode())

    def count(self, method: str) -> int:
        return sum(request.method == method for request in self.sent)

    def reading(self, live: bool = False) -> Broker:
        return connectors(self.client, lambda: datetime.now(UTC))[0][live]

    def placing(self, live: bool = False) -> Trader:
        return connectors(self.client, lambda: datetime.now(UTC))[1][live]


@pytest.mark.parametrize(
    ("live", "name", "host"),
    [(False, "alpaca-paper", "paper-api.alpaca.markets"), (True, "alpaca", "api.alpaca.markets")],
)
async def test_reads_the_right_account_and_never_borrowed_money(
    live: bool, name: str, host: str
) -> None:
    alpaca = Alpaca()
    broker = alpaca.reading(live)
    portfolio = await assert_broker_contract(broker, "", KEYS)
    assert (broker.id, broker.demo, broker.sample) == (name, not live, False)
    assert broker.login_url("state", KEYS) is None
    assert [(c.currency, c.amount) for c in portfolio.cash] == [("USD", Decimal("122086.5"))]
    (held,) = portfolio.holdings
    assert (held.symbol, held.market, held.quantity) == ("AAPL", "NASDAQ", Decimal(5))
    assert (held.average_price, held.last_price) == (Decimal("100.0"), Decimal("120.0"))
    assert (held.value, held.profit) == (Decimal("600.0"), Decimal("100.0"))
    await alpaca.placing(live).place(TOKEN, TO_PLACE)
    assert {request.url.host for request in alpaca.sent} == {host}
    for request in alpaca.sent:
        assert request.headers["APCA-API-KEY-ID"] == KEYS["api_key"]
        assert request.headers["APCA-API-SECRET-KEY"] == KEYS["api_secret"]


async def test_the_login_lasts_and_hides_the_account_number() -> None:
    now = datetime(2026, 12, 24, 2, tzinfo=UTC)
    alpaca = Alpaca()
    broker = connectors(alpaca.client, lambda: now)[0][0]
    session = await broker.exchange("anything", {k: f" {v}\n" for k, v in KEYS.items()})
    assert session.token.get_secret_value() == TOKEN
    assert session.expires_at == now + timedelta(days=365)
    assert session.account_label == "Account ending _123"
    assert (await broker.portfolio(TOKEN)).as_of.isoformat() == "2026-12-23"  # still in New York


async def test_a_short_is_below_zero_and_what_the_app_cannot_show_is_left_out() -> None:
    rows = [
        {**POSITION, "side": "short", "qty": "-1.5", "current_price": None},
        {**POSITION, "asset_class": "crypto", "symbol": "BTCUSD"},
    ]
    (held,) = (await Alpaca(positions=(200, rows)).reading().portfolio(TOKEN)).holdings
    assert held.quantity == Decimal("-1.5")
    assert held.last_price is None


async def test_the_account_and_positions_are_read_at_the_same_time() -> None:
    both = asyncio.Barrier(2)

    async def answer(request: httpx.Request) -> httpx.Response:
        async with asyncio.timeout(2):
            await both.wait()  # passes only when both requests are under way
        return httpx.Response(200, json=ACCOUNT if "account" in request.url.path else [POSITION])

    client = new_client(httpx.MockTransport(answer))
    broker = connectors(client, lambda: datetime.now(UTC))[0][0]
    assert (await broker.portfolio(TOKEN)).holdings


@pytest.mark.parametrize("method", ["GET", "POST", "DELETE"])
async def test_the_reading_side_cannot_send_an_order(method: str) -> None:
    alpaca = Alpaca()
    for path in ("/v2/orders", f"/v2/orders/{ORDER['id']}", "/v2/orders:by_client_order_id"):
        with pytest.raises(RuntimeError, match="may not send"):
            await alpaca.reading()._wire.request(method, path)  # type: ignore[attr-defined]
    assert not alpaca.sent


@pytest.mark.parametrize("status", [401, 403])
async def test_bad_keys_end_the_login(status: int) -> None:
    alpaca = Alpaca(account=(status, {"message": "unauthorized"}))
    with pytest.raises(LoginEnded) as error:
        await alpaca.reading().exchange("", KEYS)
    assert KEYS["api_secret"] not in str(error.value)


@pytest.mark.parametrize("keys", [{}, {"api_key": "PK"}, {"api_key": "P K", "api_secret": "é"}])
async def test_keys_that_cannot_be_right_are_not_sent(keys: dict[str, str]) -> None:
    alpaca = Alpaca()
    with pytest.raises(LoginEnded):
        await alpaca.reading().exchange("", keys)
    assert not alpaca.sent


@pytest.mark.parametrize(
    "answer",
    [[], "no", {"id": "a"}, {**ACCOUNT, "cash": "lots"}, {**ACCOUNT, "currency": "EUR"}],
)
async def test_a_malformed_account_is_a_broker_error(answer: Any) -> None:
    broker = Alpaca(account=(200, answer)).reading()
    with pytest.raises(BrokerError):
        await broker.exchange("", KEYS)
    with pytest.raises(BrokerError):
        await broker.portfolio(TOKEN)


@pytest.mark.parametrize("answer", [{}, [{}], [{**POSITION, "qty": None}], ["AAPL"]])
async def test_malformed_positions_and_orders_are_a_broker_error(answer: Any) -> None:
    alpaca = Alpaca(positions=(200, answer), orders=(200, answer), find=(200, answer))
    with pytest.raises(BrokerError):
        await alpaca.reading().portfolio(TOKEN)
    with pytest.raises(BrokerError):
        await alpaca.placing().orders(TOKEN)
    with pytest.raises(BrokerError):
        await alpaca.placing().find(TOKEN, CLIENT_ID)


async def test_places_a_limit_order_for_the_day() -> None:
    alpaca = Alpaca()
    assert await alpaca.placing().place(TOKEN, TO_PLACE) == ORDER["id"]
    assert json.loads(alpaca.sent[0].content) == {
        "symbol": "AAPL",
        "side": "buy",
        "type": "limit",
        "time_in_force": "day",
        "qty": "2",
        "limit_price": "150.10",
        "client_order_id": CLIENT_ID,
    }


async def test_an_order_for_another_exchange_is_not_sent() -> None:
    alpaca = Alpaca()
    with pytest.raises(Rejected):
        await alpaca.placing().place(TOKEN, TO_PLACE.model_copy(update={"exchange": "NSE"}))
    assert not alpaca.sent


@pytest.mark.parametrize(
    ("status", "code", "words"),
    [(403, 40310000, "insufficient buying power"), (422, 42210000, "invalid limit_price")],
)
async def test_a_refused_order_says_why(status: int, code: int, words: str) -> None:
    alpaca = Alpaca(place=(status, {"code": code, "message": words}))
    with pytest.raises(Rejected, match=words):
        await alpaca.placing().place(TOKEN, TO_PLACE)
    assert len(alpaca.sent) == 1


@pytest.mark.parametrize(
    "answer", [httpx.ReadTimeout, httpx.RemoteProtocolError, (500, None), (200, None), (200, {})]
)
async def test_a_lost_answer_is_unknown_and_never_sent_again(answer: Answer) -> None:
    alpaca = Alpaca(place=answer)
    with pytest.raises(OutcomeUnknown):
        await alpaca.placing().place(TOKEN, TO_PLACE)
    assert alpaca.count("POST") == 1


async def test_a_used_client_id_gives_the_order_that_exists() -> None:
    alpaca = Alpaca(place=SAME_ID, find=(200, {**ORDER, "limit_price": "150.1"}))
    assert await alpaca.placing().place(TOKEN, TO_PLACE) == ORDER["id"]
    assert alpaca.count("POST") == 1


@pytest.mark.parametrize("answer", [NOT_FOUND, httpx.ReadTimeout, (401, {}), (500, None)])
async def test_a_used_client_id_that_cannot_be_looked_up_is_unknown(answer: Answer) -> None:
    with pytest.raises(OutcomeUnknown):
        await Alpaca(place=SAME_ID, find=answer).placing().place(TOKEN, TO_PLACE)


async def test_a_client_id_of_a_different_order_is_refused() -> None:
    with pytest.raises(Rejected, match="different order") as error:
        await Alpaca(place=SAME_ID).placing().place(TOKEN, TO_PLACE)  # at 150, not 150.10
    assert not isinstance(error.value, OutcomeUnknown)


async def test_finds_an_order_by_our_id() -> None:
    alpaca = Alpaca()
    found = await alpaca.placing().find(TOKEN, CLIENT_ID)
    assert found is not None
    assert (found.order_id, found.client_order_id) == (ORDER["id"], CLIENT_ID)
    assert (found.side, found.quantity, found.price) == ("BUY", 2, Decimal(150))
    assert (found.status, found.broker_status) == ("open", "accepted")
    assert alpaca.sent[0].url.params["client_order_id"] == CLIENT_ID


async def test_only_alpacas_own_word_means_there_is_no_such_order() -> None:
    assert await Alpaca(find=NOT_FOUND).placing().find(TOKEN, CLIENT_ID) is None
    for answer in ((404, None), (200, {**ORDER, "client_order_id": "another"})):
        with pytest.raises(BrokerError):
            await Alpaca(find=answer).placing().find(TOKEN, CLIENT_ID)


async def test_lists_orders_and_leaves_out_those_not_for_whole_shares() -> None:
    rows = [
        {**ORDER, "status": word, "filled_qty": "1"}
        for word in ("partially_filled", "filled", "canceled", "expired", "rejected", "surprise")
    ]
    other = [
        {**ORDER, "qty": "0.5"},
        {**ORDER, "qty": None, "notional": "10"},
        {**ORDER, "asset_class": "crypto"},
        {**ORDER, "side": None, "symbol": ""},
    ]
    alpaca = Alpaca(orders=(200, rows + other))
    listed = await alpaca.placing().orders(TOKEN)
    assert [order.status for order in listed] == [
        "open",
        "filled",
        "cancelled",
        "cancelled",
        "rejected",
        "unknown",
    ]
    assert {order.filled_quantity for order in listed} == {1}
    assert alpaca.sent[0].url.params["status"] == "all"


async def test_cancels_once() -> None:
    order_id = str(ORDER["id"])
    alpaca = Alpaca()
    await alpaca.placing().cancel(TOKEN, order_id)
    refused = Alpaca(cancel=(422, {"code": 42210000, "message": "order is not cancelable"}))
    with pytest.raises(Rejected, match="not cancelable"):
        await refused.placing().cancel(TOKEN, order_id)
    lost = Alpaca(cancel=httpx.ReadTimeout)
    with pytest.raises(OutcomeUnknown):
        await lost.placing().cancel(TOKEN, order_id)
    assert [a.count("DELETE") for a in (alpaca, refused, lost)] == [1, 1, 1]


@pytest.fixture
def check(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Alpaca]:
    """Runs scripts/broker-check.py against the stand-in."""

    def run(*arguments: str, broker: str = "alpaca-paper", **changed: Answer) -> Alpaca:
        alpaca = Alpaca(**changed)
        monkeypatch.setattr(
            harness.brokers,
            "real_connectors",
            lambda client: connectors(alpaca.client, lambda: datetime.now(UTC)),
        )
        monkeypatch.setenv("BROKER", broker)
        for name, value in KEYS.items():
            monkeypatch.setenv(name.upper(), value)
        script = Path(__file__).parents[3] / "scripts" / "broker-check.py"
        asyncio.run(runpy.run_path(str(script))["main"](list(arguments)))
        return alpaca

    return run


def test_the_check_script_reads_and_prints_no_key(
    check: Callable[..., Alpaca], capsys: pytest.CaptureFixture[str]
) -> None:
    alpaca = check()
    printed = capsys.readouterr().out
    assert "Log in: " in printed and " ms" in printed and "Holdings: 1" in printed
    assert {request.method for request in alpaca.sent} == {"GET"}
    assert not any(value in printed for value in KEYS.values())
    with pytest.raises(SystemExit) as stopped:
        check(account=(422, {"code": 1, "message": f"bad {KEYS['api_secret']}"}))
    assert KEYS["api_secret"] not in str(stopped.value)


def test_the_check_script_needs_a_flag_for_a_real_account(check: Callable[..., Alpaca]) -> None:
    with pytest.raises(SystemExit, match="--real-read"):
        check(broker="alpaca")
    assert check("--real-read", broker="alpaca").sent
