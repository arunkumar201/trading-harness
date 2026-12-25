"""Real and demo brokers: their switch, a person's keys, and orders that a person confirms."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from api_support import Client, Connect, database_down, until
from auth.test_auth_roles import PASSWORD, code, make_logins_old, people
from auth.test_auth_roles import TOKEN as SCRIPT
from broker_support import ACCOUNT, SECRETS, TOKEN, Fakes, FakeTrader, holding
from harness.brokers import Cash, real_connectors
from harness.brokers.errors import BrokerError, LoginEnded, OutcomeUnknown, Rejected
from harness.brokers.wire import new_client
from harness_api.broker_connections import BrokerTools
from harness_api.broker_orders import BrokerOrders
from harness_api.context import Caller, Role, acting_as
from harness_api.db import AuditRow, BrokerConnectionRow, BrokerOrderRow
from harness_api.http import ApiError
from harness_api.integrations.broker import SWITCH_OF
from harness_api.integrations.catalogue import catalogue
from harness_api.schemas import BrokerOrderRequest
from pydantic import SecretStr, ValidationError
from sqlalchemy import select
from test_brokers import BROKERS, age, states
from test_integrations import turn
from test_mcp import call, make_key, rpc
from test_trust import files

KEY = "k" * 32
PAPER, REAL = f"{BROKERS}/alpaca-paper", f"{BROKERS}/zerodha"
BUY = {"symbol": "AAPL", "exchange": "US", "side": "BUY", "quantity": 2, "price": "100.00"}
SELL = {**BUY, "side": "SELL"}
INFY = {"symbol": "INFY", "exchange": "NSE", "side": "BUY", "quantity": 2, "price": "1500.05"}


@asynccontextmanager
async def app(
    connect: Connect, fakes: Fakes, mode: str = "demo", *, on: bool = True, **settings: Any
) -> AsyncIterator[Client]:
    settings = {"broker_tokens_secret": KEY, "broker_orders": mode, **settings}
    async with connect(connectors=fakes, **settings) as client:
        if on and "harness_password" not in settings:
            await turn(client, True, "alpaca")
            await turn(client, True, "zerodha")
        yield client


async def join(client: Client, broker: str = PAPER) -> None:
    """Save the keys and log in."""
    assert (await client.put(f"{broker}/keys", json={"keys": SECRETS})).status_code == 200
    login = (await client.post(f"{broker}/connect")).json()
    done = await client.post(f"{broker}/callback", json={"state": login["state"]})
    assert done.status_code == 200, done.text


async def draft(client: Client, order: dict[str, Any], broker: str = PAPER) -> str:
    made = await client.post(f"{broker}/orders/preview", json=order)
    assert made.status_code == 201, made.text
    assert made.json()["status"] == "draft"
    return str(made.json()["id"])


async def confirm(client: Client, order_id: str, broker: str = PAPER) -> Any:
    return await client.post(f"{broker}/orders/{order_id}/confirm")


async def sent(client: Client, order: dict[str, Any], broker: str = PAPER) -> dict[str, Any]:
    reply = await confirm(client, await draft(client, order, broker), broker)
    assert reply.status_code == 200, reply.text
    return dict(reply.json())


async def refused(client: Client, order: dict[str, Any], broker: str = PAPER) -> str:
    reply = await client.post(f"{broker}/orders/preview", json=order)
    assert code(reply) == (409, "conflict"), reply.text
    return str(reply.json()["error"]["message"])


async def audited(client: Client) -> list[AuditRow]:
    async with client.services.sessions() as session:
        rows = await session.scalars(select(AuditRow).order_by(AuditRow.seq))
        return [row for row in rows if "broker" in row.action]


async def listed(client: Client, broker: str = PAPER) -> dict[str, Any]:
    reply = await client.get(f"{broker}/orders")
    assert reply.status_code == 200, reply.text
    return dict(reply.json())


# --- the switch ---------------------------------------------------------------------------------


async def test_every_connector_has_a_switch_that_starts_off() -> None:
    async with new_client() as client:
        brokers, traders = real_connectors(client)
    assert {b.id for b in brokers} == {t.id for t in traders} == set(SWITCH_OF)
    demo = {b.id: b.demo for b in brokers}
    assert all(trader.demo == demo[trader.id] for trader in traders)
    for name in set(SWITCH_OF.values()):
        assert not catalogue()[name].on_by_default(None)  # type: ignore[arg-type]


async def test_a_broker_that_is_off_is_not_there(connect: Connect) -> None:
    fakes = Fakes()
    async with app(connect, fakes, on=False) as client:
        assert not {"alpaca-paper", "zerodha"} & states(await client.get(BROKERS)).keys()
        keys = {"keys": SECRETS}
        assert code(await client.put(f"{PAPER}/keys", json=keys)) == (404, "not_found")
        assert code(await client.post(f"{PAPER}/connect")) == (404, "not_found")
        await turn(client, True, "alpaca")
        assert "alpaca-paper" in states(await client.get(BROKERS))
        await join(client)
        order = await draft(client, BUY)

        await turn(client, False, "alpaca")
        assert "alpaca-paper" not in states(await client.get(BROKERS))
        assert code(await client.get(f"{PAPER}/portfolio")) == (404, "not_found")
        assert code(await confirm(client, order)) == (404, "not_found")
        assert code(await client.post(f"{PAPER}/orders/preview", json=BUY)) == (404, "not_found")
        assert (await listed(client))["up_to_date"] is False
        # What is kept can go all the same, and the broker isn't told.
        assert (await client.delete(PAPER)).status_code == 200
        assert fakes.paper.logged_out == [] and fakes.paper_trader.placed == []


async def test_without_a_key_of_its_own_the_server_offers_none(connect: Connect) -> None:
    async with connect(connectors=Fakes()) as client:
        view = await turn(client, True, "alpaca")
        assert view["state"] == "needs_setup"
        assert "alpaca-paper" not in states(await client.get(BROKERS))


# --- keys ---------------------------------------------------------------------------------------


async def test_keys_are_kept_sealed_and_never_shown(
    connect: Connect, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    fakes = Fakes()
    async with app(connect, fakes) as client:
        said: list[str] = []

        async def keep(method: str, path: str, **body: Any) -> Any:
            reply = await client.request(method, path, **body)
            said.append(reply.text)
            return reply

        assert code(await keep("POST", f"{PAPER}/connect")) == (409, "conflict")  # keys first
        for wrong in ({}, {"api_key": "x"}, {**SECRETS, "more": "x"}, {**SECRETS, "api_key": " "}):
            reply = await keep("PUT", f"{PAPER}/keys", json={"keys": wrong})
            assert code(reply) == (422, "invalid_request")
        practice = await keep("PUT", f"{BROKERS}/practice/keys", json={"keys": {}})
        assert code(practice) == (409, "conflict")

        view = (await keep("PUT", f"{PAPER}/keys", json={"keys": SECRETS})).json()["brokers"]
        [one] = [b for b in view if b["id"] == "alpaca-paper"]
        assert (one["keys_saved"], one["state"], one["demo"], one["can_order"]) == (
            *(True, "not_connected"),
            *(True, True),
        )
        assert one["keys"] == [
            {"name": "api_key", "label": "API key", "secret": False},
            {"name": "api_secret", "label": "API secret", "secret": True},
        ]
        login = (await keep("POST", f"{PAPER}/connect")).json()
        assert login["login_url"] is None
        await keep("POST", f"{PAPER}/callback", json={"state": login["state"], "code": ""})
        assert fakes.paper.logins == [{"code": "", **SECRETS}]
        await keep("GET", f"{PAPER}/portfolio")
        order = (await keep("POST", f"{PAPER}/orders/preview", json=BUY)).json()["id"]
        await keep("POST", f"{PAPER}/orders/{order}/confirm")
        await keep("GET", f"{PAPER}/orders")
        await keep("GET", BROKERS)
        await keep("GET", "/api/v1/audit")

        async with client.services.sessions() as session:
            row = await session.scalar(select(BrokerConnectionRow))
            log = [
                (r.action, r.before, r.after, r.reason)
                for r in await session.scalars(select(AuditRow))
            ]
        assert row is not None and row.sealed and row.sealed_keys
        export = str(files(await client.post("/api/v1/account/export", json={})))
        out = capsys.readouterr()
        everything = [*said, str(log), row.sealed, row.sealed_keys, export]
        everything += [caplog.text, out.out, out.err]
        for secret in (*SECRETS.values(), TOKEN):
            assert not any(secret in text for text in everything)
        assert ACCOUNT not in str(log)
        assert "broker_orders.json" in export and "b-" in export

        # A server whose key was changed can't read them, and says so instead of using them.
        client.services.brokers._key = SecretStr("z" * 32)
        assert states(await client.get(BROKERS))["alpaca-paper"] == "login_needed"
        assert code(await client.post(f"{PAPER}/connect")) == (409, "conflict")


async def test_new_keys_end_the_login_and_disconnecting_forgets_both(connect: Connect) -> None:
    fakes = Fakes()
    async with app(connect, fakes) as client:
        await join(client)
        waiting = (await client.post(f"{PAPER}/connect")).json()["state"]
        reply = await client.put(f"{PAPER}/keys", json={"keys": SECRETS})
        assert states(reply)["alpaca-paper"] == "not_connected"
        assert fakes.paper.logged_out == [TOKEN]
        assert code(await client.get(f"{PAPER}/portfolio")) == (409, "conflict")
        late = await client.post(f"{PAPER}/callback", json={"state": waiting})
        assert code(late) == (409, "conflict")  # it was begun with the keys before

        await join(client)
        assert (await client.delete(PAPER)).status_code == 200
        async with client.services.sessions() as session:
            assert await session.scalar(select(BrokerConnectionRow)) is None
        assert fakes.paper.logged_out == [TOKEN] * 2


async def test_a_real_brokers_token_needs_the_servers_own_key(connect: Connect) -> None:
    """Never the key in the code, that practice tokens may use."""
    async with app(connect, Fakes()) as client:
        connections = client.services.brokers
        connections._key = None
        with pytest.raises(ApiError, match="BROKER_TOKENS_SECRET"):
            connections._vault(connections.broker("alpaca-paper")).require()
        connections._vault(connections.broker("practice")).require()


# --- sending ------------------------------------------------------------------------------------


async def test_a_confirmed_order_is_sent_and_followed(connect: Connect) -> None:
    fakes = Fakes()
    async with app(connect, fakes) as client:
        await join(client)
        order_id = await draft(client, BUY)
        assert fakes.paper_trader.placed == []
        [shown] = (await listed(client))["orders"]
        assert (shown["status"], shown["value"], shown["currency"]) == ("draft", "200.00", "USD")

        order = (await confirm(client, order_id)).json()
        [placed] = fakes.paper_trader.placed
        assert (placed.symbol, placed.quantity, placed.price) == ("AAPL", 2, Decimal("100.00"))
        assert order["status"] == "open"
        assert order["broker_order_id"] == f"b-{placed.client_order_id}"
        assert order["client_order_id"] == placed.client_order_id

        fakes.paper_trader.change(placed.client_order_id, filled_quantity=1)
        assert (await listed(client))["orders"][0]["filled_quantity"] == 1
        fakes.paper_trader.change(placed.client_order_id, filled_quantity=2, status="filled")
        now = await listed(client)
        assert (now["up_to_date"], now["orders"][0]["status"]) == (True, "filled")

        rows = [row for row in await audited(client) if row.action.startswith("order.")]
        assert [row.action.removeprefix("order.broker_") for row in rows] == [
            *("preview", "confirm", "outcome", "outcome"),
        ]
        assert json.loads(rows[-1].after or "")["broker_order"]["status"] == "filled"
        assert all(
            row.target == "alpaca-paper" and ACCOUNT not in (row.after or "") for row in rows
        )


async def test_confirming_twice_sends_once(connect: Connect) -> None:
    fakes = Fakes()
    fakes.paper_trader.seconds = 0.1
    async with app(connect, fakes) as client:
        await join(client)
        order_id = await draft(client, BUY)
        both = await asyncio.gather(*(confirm(client, order_id) for _ in range(5)))
        assert {reply.status_code for reply in both} == {200}
        assert {reply.json()["status"] for reply in both} <= {"sending", "open"}
        assert (await confirm(client, order_id)).json()["status"] == "open"
        assert len(fakes.paper_trader.placed) == 1


@pytest.mark.parametrize(
    ("failure", "status"),
    [
        (Rejected("Not enough margin."), "rejected"),
        (LoginEnded("Log in again."), "rejected"),
        (OutcomeUnknown("No answer."), "unknown"),
        (BrokerError("It can't be reached."), "unknown"),
        (RuntimeError("a fault that names a secret"), "unknown"),
        (TimeoutError(), "unknown"),
    ],
)
async def test_what_the_broker_answers(connect: Connect, failure: Exception, status: str) -> None:
    fakes = Fakes()
    fakes.paper_trader.failure = failure
    async with app(connect, fakes) as client:
        await join(client)
        order = await sent(client, BUY)
        assert order["status"] == status
        assert order["message"] and "secret" not in order["message"]
        # Nothing sends it again: not a second press and not looking at it.
        fakes.paper_trader.failure = None
        assert (await confirm(client, order["id"])).json()["status"] == status
        assert (await listed(client))["orders"][0]["status"] == status
        assert len(fakes.paper_trader.placed) == 1


async def test_a_lost_answer_is_looked_up(connect: Connect) -> None:
    fakes = Fakes()
    fakes.paper_trader.failure, fakes.paper_trader.took_it = OutcomeUnknown("No answer."), True
    async with app(connect, fakes) as client:
        await join(client)
        assert (await sent(client, BUY))["status"] == "unknown"
        [found] = (await listed(client))["orders"]
        assert (found["status"], found["message"]) == ("open", None)
        assert found["broker_order_id"].startswith("b-")
        assert len(fakes.paper_trader.placed) == 1


@pytest.mark.parametrize("took_it", [True, False])
async def test_an_order_left_half_sent_is_unknown_and_never_sent_again(
    connect: Connect, took_it: bool
) -> None:
    """The app stopped between taking the draft and the broker's answer."""
    fakes = Fakes()
    async with app(connect, fakes) as client:
        await join(client)
        order_id = await draft(client, BUY)
        clock = client.services.broker_orders._clock
        async with client.services.sessions.begin() as session:
            row = await session.get(BrokerOrderRow, order_id)
            assert row is not None
            ours = row.client_order_id
            row.status, row.sent_at = "sending", clock() - timedelta(minutes=5)
        assert (await confirm(client, order_id)).json()["status"] == "unknown"
        if took_it:
            fakes.paper_trader.add("AAPL", "BUY", 2, Decimal(100), ours)
        assert (await listed(client))["orders"][0]["status"] == ("open" if took_it else "unknown")
        assert fakes.paper_trader.placed == []


async def test_a_browser_that_goes_away_does_not_stop_the_order(connect: Connect) -> None:
    fakes = Fakes()
    fakes.paper_trader.seconds = 0.2
    async with app(connect, fakes) as client:
        await join(client)
        order_id = await draft(client, BUY)
        request = asyncio.create_task(confirm(client, order_id))

        async def on_its_way() -> bool:
            return bool(fakes.paper_trader.placed)

        await until(on_its_way)
        request.cancel()
        await client.services.broker_orders.close()  # as when the server stops
        assert (await listed(client))["orders"][0]["status"] == "open"


async def test_when_the_answer_can_not_be_saved_it_says_unknown(connect: Connect) -> None:
    fakes = Fakes()
    async with app(connect, fakes) as client:
        await join(client)
        order_id = await draft(client, BUY)
        place = fakes.paper_trader.place
        gone = database_down(client.services)

        async def then_the_database_goes(token: str, order: Any) -> str:
            sent_as = await place(token, order)
            gone.__enter__()
            return sent_as

        fakes.paper_trader.place = then_the_database_goes  # type: ignore[method-assign]
        try:
            assert code(await confirm(client, order_id)) == (503, "outcome_unknown")
        finally:
            gone.__exit__(None, None, None)
        assert len(fakes.paper_trader.placed) == 1


async def test_a_draft_runs_out_after_five_minutes(connect: Connect) -> None:
    fakes = Fakes()
    async with app(connect, fakes) as client:
        await join(client)
        order_id = await draft(client, BUY)
        await age(client, BrokerOrderRow, "expires_at", timedelta(minutes=5))
        assert code(await confirm(client, order_id)) == (410, "draft_expired")
        assert (await listed(client))["orders"] == []
        assert fakes.paper_trader.placed == []


# --- cancelling ---------------------------------------------------------------------------------


async def test_cancelling_works_while_trading_is_stopped(connect: Connect) -> None:
    fakes = Fakes()
    async with app(connect, fakes) as client:
        await join(client)
        order = await sent(client, BUY)
        waiting = await draft(client, BUY)
        await client.post("/api/v1/paper/kill-switch", json={"engaged": True, "reason": "Stop"})
        done = await client.delete(f"{PAPER}/orders/{order['id']}")
        assert (done.status_code, done.json()["status"]) == (200, "cancelled")
        assert fakes.paper_trader.cancelled == [order["broker_order_id"]]
        assert code(await client.delete(f"{PAPER}/orders/{order['id']}")) == (409, "conflict")
        # A draft is only thrown away here.
        assert (await client.delete(f"{PAPER}/orders/{waiting}")).json()["status"] == "cancelled"
        assert len(fakes.paper_trader.cancelled) == 1
        assert (await confirm(client, waiting)).json()["status"] == "cancelled"
        assert len(fakes.paper_trader.placed) == 1


async def test_a_cancel_without_an_answer_says_so(connect: Connect) -> None:
    fakes = Fakes()
    async with app(connect, fakes) as client:
        await join(client)
        order = await sent(client, BUY)
        fakes.paper_trader.cancel_failure = OutcomeUnknown("No answer.")
        path = f"{PAPER}/orders/{order['id']}"
        assert code(await client.delete(path)) == (503, "outcome_unknown")
        fakes.paper_trader.cancel_failure = Rejected("It is filled.")
        assert code(await client.delete(path)) == (400, "tool_error")
        assert (await listed(client))["orders"][0]["status"] == "open"


# --- the checks ---------------------------------------------------------------------------------


async def test_the_setting_decides_where_orders_may_go(connect: Connect) -> None:
    for mode, paper_ok, real_ok in (("off", 0, 0), ("demo", 1, 0), ("live", 1, 1)):
        fakes = Fakes()
        async with app(connect, fakes, mode) as client:
            await join(client)
            await join(client, REAL)
            view = (await client.get(BROKERS)).json()["brokers"]
            can = {b["id"]: b["can_order"] for b in view}
            assert (can["alpaca-paper"], can["zerodha"], can["practice"]) == (
                *(bool(paper_ok), bool(real_ok)),
                False,
            )
            services = (await client.get("/api/v1/services")).json()
            assert services["live_trading"] is (mode == "live")
            for broker, order, ok in ((PAPER, BUY, paper_ok), (REAL, INFY, real_ok)):
                if ok:
                    assert (await sent(client, order, broker))["status"] == "open"
                else:
                    await refused(client, order, broker)
            assert len(fakes.paper_trader.placed) == paper_ok
            assert len(fakes.real_trader.placed) == real_ok


async def test_a_draft_from_before_the_setting_was_changed_is_not_sent(connect: Connect) -> None:
    fakes = Fakes()
    async with app(connect, fakes, "live") as client:
        await join(client, REAL)
        order_id = await draft(client, INFY, REAL)
    async with app(connect, fakes, "demo") as client:
        assert code(await confirm(client, order_id, REAL)) == (409, "conflict")
        assert fakes.real_trader.placed == []


async def test_a_trader_that_does_not_agree_it_is_a_demo_gets_nothing(connect: Connect) -> None:
    fakes = Fakes()
    fakes.paper.demo = False
    async with app(connect, fakes) as client:
        await join(client)
        assert "demo" in await refused(client, BUY)


async def test_practice_brokers_take_no_orders(connect: Connect) -> None:
    async with app(connect, Fakes(), "live") as client:
        assert "takes no orders" in await refused(client, BUY, f"{BROKERS}/practice")


async def test_the_kill_switch_stops_a_draft_that_was_made_before(connect: Connect) -> None:
    fakes = Fakes()
    async with app(connect, fakes) as client:
        await join(client)
        buy, sell = await draft(client, BUY), await draft(client, SELL)
        state = "/api/v1/paper/trading-state"
        for now, buys, sells in (("HALTED", 409, 409), ("REDUCING", 409, 200)):
            body = {"state": now, "reason": "a test"}
            assert (await client.post(state, json=body)).status_code == 200
            assert (await confirm(client, buy)).status_code == buys
            assert (await confirm(client, sell)).status_code == sells
        assert [order.side for order in fakes.paper_trader.placed] == ["SELL"]
        assert "trading_state" in {row.reason for row in await audited(client)}


async def test_a_stop_while_the_broker_is_asked_still_counts(connect: Connect) -> None:
    fakes = Fakes()
    async with app(connect, fakes) as client:
        await join(client)
        order_id = await draft(client, BUY)
        fakes.paper.seconds = 0.3
        confirming = asyncio.create_task(confirm(client, order_id))
        await asyncio.sleep(0.1)
        await client.post("/api/v1/paper/kill-switch", json={"engaged": True, "reason": "Stop"})
        assert code(await confirming) == (409, "conflict")
        assert fakes.paper_trader.placed == []


async def test_an_account_whose_books_can_not_be_read_sends_nothing(connect: Connect) -> None:
    fakes = Fakes()
    async with app(connect, fakes) as client:
        await join(client)
        paper = client.services.paper
        paper.books = type(paper.books)("unreadable", "It can't be read.")
        await refused(client, BUY)


async def limits(client: Client, **changes: Any) -> None:
    now = (await client.get("/api/v1/paper/account")).json()["limits"]
    body = {"limits": {**now, **changes}, "reason": "a test"}
    reply = await client.post("/api/v1/paper/limits", json=body)
    assert reply.status_code == 200, reply.text


async def test_the_limits_count_for_real_orders(connect: Connect) -> None:
    fakes = Fakes()
    async with app(connect, fakes, "live", broker_max_order_usd="250") as client:
        await join(client)
        await join(client, REAL)
        await limits(client, max_quantity=5, max_order_value="3000.10")
        assert "at most 5 shares" in await refused(client, {**BUY, "quantity": 6, "price": "1"})
        assert "USD 250.00" in await refused(client, {**BUY, "price": "125.01"})
        assert "INR 3,000.10" in await refused(client, {**INFY, "price": "1500.06"}, REAL)
        waiting = await draft(client, INFY, REAL)  # exactly the limit
        await limits(client, max_order_value="3000.00")  # changed after the preview
        assert code(await confirm(client, waiting, REAL)) == (409, "conflict")
        assert (await sent(client, {**BUY, "price": "125.00"}))["status"] == "open"
        assert fakes.real_trader.placed == []


async def test_only_so_many_in_a_second_for_the_whole_organisation(connect: Connect) -> None:
    fakes = Fakes()
    async with app(connect, fakes, "live") as client:
        await join(client)
        await join(client, REAL)
        await limits(client, max_orders_per_second=1)
        one, two = await draft(client, BUY), await draft(client, INFY, REAL)
        now = datetime(2026, 12, 18, 11, 2, tzinfo=UTC)
        client.services.broker_orders._clock = lambda: now
        assert (await confirm(client, one)).json()["status"] == "open"
        late = await confirm(client, two, REAL)
        assert code(late) == (429, "too_many_requests") and late.headers["Retry-After"] == "1"
        now += timedelta(seconds=1)  # the draft is still there
        assert (await confirm(client, two, REAL)).json()["status"] == "open"


async def test_only_what_is_held_can_be_sold(connect: Connect) -> None:
    fakes = Fakes()
    fakes.paper.holdings += [
        holding("AAPL", "50", "INR"),
        holding("USDX", "9", kind="currency_future"),
    ]
    fakes.paper.positions = [holding("AAPL", "-2"), holding("NEW", "5")]
    async with app(connect, fakes) as client:
        await join(client)
        assert "at most 8 AAPL" in await refused(client, {**SELL, "quantity": 9})
        for symbol in ("MSFT", "USDX", "NEW"):  # not held, no share, and bought only today
            assert "at most 0" in await refused(client, {**SELL, "symbol": symbol})
        # Sells that wait take their part: one made at the broker itself, and one made here.
        fakes.paper_trader.add("AAPL", "SELL", 3, Decimal(100), "elsewhere1")
        fakes.paper_trader.change("elsewhere1", filled_quantity=1)
        assert (await sent(client, {**SELL, "quantity": 4}))["status"] == "open"
        assert "at most 2 AAPL" in await refused(client, {**SELL, "quantity": 3})


async def test_two_sells_at_once_never_sell_more_than_is_held(connect: Connect) -> None:
    """Each saw all ten as free, and the broker doesn't list the first one yet."""
    fakes = Fakes()
    fakes.paper_trader.failure = OutcomeUnknown("No answer.")
    async with app(connect, fakes) as client:
        await join(client)
        orders = [await draft(client, {**SELL, "quantity": 6}) for _ in range(3)]
        fakes.paper.seconds = 0.05
        replies = await asyncio.gather(*(confirm(client, order) for order in orders))
        assert sorted(reply.status_code for reply in replies) == [200, 409, 409]
        assert len(fakes.paper_trader.placed) == 1


async def test_a_buy_needs_cash_in_its_currency(connect: Connect) -> None:
    fakes = Fakes()
    fakes.paper.cash = [Cash(currency="USD", amount=Decimal("199.99"))]
    fakes.real.cash = [Cash(currency="USD", amount=Decimal(1_000_000))]
    async with app(connect, fakes, "live") as client:
        await join(client)
        await join(client, REAL)
        assert "USD 199.99" in await refused(client, BUY)
        assert "no INR cash" in await refused(client, INFY, REAL)
        fakes.paper.cash = [Cash(currency="USD", amount=Decimal(200))]
        order_id = await draft(client, BUY)
        fakes.paper.cash = [Cash(currency="USD", amount=Decimal(100))]
        assert code(await confirm(client, order_id)) == (409, "conflict")
        # Alpaca doesn't take waiting buys off its cash, so they are taken off here.
        fakes.paper.cash = [Cash(currency="USD", amount=Decimal(300))]
        fakes.paper_trader.add("MSFT", "BUY", 2, Decimal(100), "elsewhere1")
        assert "USD 100.00" in await refused(client, BUY)
        fakes.paper_trader.add("MSFT", "BUY", 1, None, "elsewhere2")
        assert "without a price" in await refused(client, BUY)


async def test_an_unknown_buy_holds_on_to_its_cash(connect: Connect) -> None:
    fakes = Fakes()
    fakes.real.cash = [Cash(currency="INR", amount=Decimal(5000))]
    fakes.real_trader.failure = OutcomeUnknown("No answer.")
    async with app(connect, fakes, "live") as client:
        await join(client, REAL)
        assert (await sent(client, INFY, REAL))["status"] == "unknown"
        assert "INR 1,999.90" in await refused(client, INFY, REAL)


async def test_a_broker_that_can_not_be_read_gets_no_order(connect: Connect) -> None:
    fakes = Fakes()
    async with app(connect, fakes) as client:
        await join(client)
        order_id = await draft(client, BUY)
        fakes.paper.failure = BrokerError("It is away.")
        assert code(await confirm(client, order_id)) == (400, "tool_error")
        fakes.paper.failure, fakes.paper_trader.list_failure = None, LoginEnded("Log in again.")
        assert code(await confirm(client, order_id)) == (400, "tool_error")
        shown = await listed(client)  # nothing waits at the broker, so it isn't even asked
        assert shown["orders"][0]["status"] == "draft"
        assert fakes.paper_trader.placed == []


async def test_saved_orders_show_when_the_broker_is_away(connect: Connect) -> None:
    fakes = Fakes()
    async with app(connect, fakes) as client:
        await join(client)
        await sent(client, BUY)
        fakes.paper_trader.list_failure = BrokerError("It is away.")
        shown = await listed(client)
        assert (shown["up_to_date"], shown["note"]) == (False, "It is away.")
        assert shown["orders"][0]["status"] == "open"


@pytest.mark.parametrize(
    "change",
    [
        *({"quantity": 0}, {"quantity": 1.5}, {"quantity": -1}, {"quantity": 100_001}),
        *({"price": "0"}, {"price": "-1"}, {"price": "1.001"}, {"price": "NaN"}),
        *({"side": "SHORT"}, {"symbol": "AA/PL"}, {"exchange": "MCX"}, {"type": "MARKET"}),
    ],
)
async def test_only_limit_orders_for_whole_shares(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        BrokerOrderRequest.model_validate(BUY | change)


async def test_the_exchange_has_to_be_one_of_the_brokers(connect: Connect) -> None:
    async with app(connect, Fakes()) as client:
        await join(client)
        assert "for US only" in await refused(client, {**BUY, "exchange": "NSE"})


# --- who ----------------------------------------------------------------------------------------


async def test_roles_and_other_people(connect: Connect) -> None:
    fakes = Fakes()
    async with app(connect, fakes, harness_password=PASSWORD) as client:
        three = await people(client)
        await turn(client, True, "alpaca")
        trader, admin, viewer = three["trader"], three["admin"], three["viewer"]
        await join(trader)
        await join(admin)
        order_id = await draft(trader, BUY)
        path = f"{PAPER}/orders/{order_id}"

        assert code(await viewer.post(f"{PAPER}/orders/preview", json=BUY)) == (403, "forbidden")
        assert code(await viewer.put(f"{PAPER}/keys", json={"keys": SECRETS})) == (403, "forbidden")
        assert code(await viewer.post(f"{path}/confirm")) == (403, "forbidden")
        assert code(await viewer.delete(path)) == (403, "forbidden")
        # An admin has a connection of their own there, and still can't see or send this one.
        assert code(await admin.post(f"{path}/confirm")) == (404, "not_found")
        assert code(await admin.delete(path)) == (404, "not_found")
        assert (await listed(admin))["orders"] == []
        entries = (await admin.get("/api/v1/audit")).text
        assert "order.broker_preview" in entries and "AAPL" not in entries

        await make_logins_old(client)
        assert code(await trader.post(f"{path}/confirm")) == (403, "fresh_login_required")
        assert code(await trader.put(f"{PAPER}/keys", json={"keys": SECRETS})) == (
            *(403, "fresh_login_required"),
        )
        assert fakes.paper_trader.placed == []
        assert (await trader.delete(path)).json()["status"] == "cancelled"


async def test_removing_a_person_removes_their_orders(connect: Connect) -> None:
    async with app(connect, Fakes(), harness_password=PASSWORD) as client:
        three = await people(client)
        await turn(client, True, "alpaca")
        await join(three["trader"])
        await draft(three["trader"], BUY)
        assert (await client.delete("/api/v1/users/a-trader")).status_code in (200, 204)
        async with client.services.sessions() as session:
            assert await session.scalar(select(BrokerOrderRow)) is None
            assert await session.scalar(select(BrokerConnectionRow)) is None


async def test_no_token_and_no_assistant_reaches_an_order(connect: Connect) -> None:
    fakes = Fakes()
    token = SCRIPT["Authorization"].removeprefix("Bearer ")
    async with app(connect, fakes, harness_password=PASSWORD, harness_api_token=token) as client:
        three = await people(client)
        await turn(client, True, "alpaca")
        trader = three["trader"]
        await join(trader)
        order_id = await draft(trader, BUY)
        path = f"{PAPER}/orders"
        key = await make_key(trader)
        client.headers.pop("Origin", None)
        client.cookies.clear()
        for headers in (SCRIPT, {"Authorization": f"Bearer {key}"}):
            for method, address, body in (
                ("POST", f"{path}/preview", BUY),
                ("POST", f"{path}/{order_id}/confirm", None),
                ("DELETE", f"{path}/{order_id}", None),
                ("GET", path, None),
                ("PUT", f"{PAPER}/keys", {"keys": SECRETS}),
            ):
                reply = await client.request(method, address, json=body, headers=headers)
                assert reply.status_code in (401, 403), (method, address, reply.text)
        names = [
            t["name"] for t in (await rpc(client, key, "tools/list")).json()["result"]["tools"]
        ]
        assert not [n for n in names if "order" in n]
        held = await call(client, key, "get_broker_holdings")
        assert "a demo account, no real money" in held["content"][0]["text"]
        assert fakes.paper_trader.placed == []


@pytest.mark.parametrize(
    "who",
    [
        Caller("token", role=Role.ADMIN, fresh=True),
        Caller("mcp", role=Role.ADMIN, fresh=True, user_id="u"),
        Caller("goal", role=Role.ADMIN, fresh=True, user_id="u"),
        Caller("session", role=Role.ADMIN, fresh=True, user_id="u", conversation="c"),  # the chat
        Caller("system", role=Role.ADMIN, fresh=True),
    ],
    ids=lambda who: who.actor,
)
async def test_the_order_service_itself_wants_a_person(connect: Connect, who: Caller) -> None:
    async with app(connect, Fakes(), "live") as client:
        orders = client.services.broker_orders
        wish = BrokerOrderRequest.model_validate(BUY)
        with acting_as(who):
            for work in (
                orders.preview("alpaca-paper", wish),
                orders.confirm("alpaca-paper", "x"),
                orders.cancel("alpaca-paper", "x"),
                orders.orders("alpaca-paper"),
                client.services.brokers.save_keys("alpaca-paper", {}),
            ):
                with pytest.raises(ApiError) as no:
                    await work
                assert (no.value.status, no.value.code) == (403, "forbidden")


async def test_what_tools_are_given_holds_no_trader(connect: Connect) -> None:
    async with app(connect, Fakes(), "live") as client:
        connections = client.services.brokers
        given = [*vars(connections).values(), *vars(BrokerTools(connections)).values()]
        given += connections._brokers.values()
        assert not [one for one in given if isinstance(one, FakeTrader | BrokerOrders)]
        assert not [one for one in given if hasattr(one, "place")]


# --- speed --------------------------------------------------------------------------------------


async def test_connected_brokers_are_read_at_once(connect: Connect) -> None:
    """Both reads have to be under way before either may end."""
    fakes = Fakes()
    async with app(connect, fakes) as client:
        await join(client)
        await join(client, REAL)
        together = asyncio.Barrier(2)
        for broker in (fakes.paper, fakes.real):
            read = broker.portfolio

            async def meet(token: str, read: Any = read) -> Any:
                async with asyncio.timeout(5):
                    await together.wait()
                return await read(token)

            broker.portfolio = meet  # type: ignore[method-assign]
        held = await client.post("/api/v1/tools/get_broker_holdings", json={"arguments": {}})
        assert held.status_code == 200, held.text
        assert len(held.json()["data"]["accounts"]) == 2


async def test_one_broker_that_fails_hides_no_other(connect: Connect) -> None:
    fakes = Fakes()
    fakes.real.failure = BrokerError("Zerodha is away.")
    async with app(connect, fakes) as client:
        await join(client)
        await join(client, REAL)
        held = (
            await client.post("/api/v1/tools/get_broker_holdings", json={"arguments": {}})
        ).json()
        assert [one["broker"] for one in held["data"]["accounts"]] == ["Fake alpaca-paper"]
        assert "Zerodha is away." in held["summary"]
