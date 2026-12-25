"""Changing a waiting order and resetting the practice account, with either writer."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from api_support import PROVIDER, Client, Connect, client_for, until
from harness_api.audit import verify
from harness_api.context import Caller, Role, acting_as
from harness_api.core import reconcile
from harness_api.core.reconcile import examine
from harness_api.db import AuditRow, DomainEventRow, FillRow, OrderRow, OutboxRow, PaperOrderRow
from harness_api.http import ApiError
from sqlalchemy import select
from test_auth import age
from test_paper_api import (
    ACCOUNT,
    LIMITS,
    ORDER,
    ORDERS,
    OWN,
    PASSWORD,
    PERFORMANCE,
    STATE,
    CoreProcess,
    Start,
    code,
    core,
    start,
    through_core,
)

__all__ = ["core", "start", "through_core"]  # fixtures

RESET = "/api/v1/paper/reset"
AGAIN = {"starting_cash": "250000.50", "reason": "A new plan"}
LOW = {**ORDER, "quantity": 10, "order_type": "LIMIT", "price": 100}


async def _waiting(client: Client, **fields: Any) -> dict[str, Any]:
    order: dict[str, Any] = (await client.post(ORDERS, json=LOW | fields)).json()
    assert order["status"] == "OPEN", order
    return order


# --- changing an order ------------------------------------------------------------------------


async def test_a_waiting_order_is_changed_in_one_step(start: Start) -> None:
    async with start() as client:
        order = await _waiting(client)
        path = f"{ORDERS}/{order['id']}"
        reply = await client.patch(path, json={"quantity": 20, "price": "101.50"})
        assert reply.status_code == 200, reply.text
        assert reply.json() == {**order, "quantity": 20, "price": "101.50"}
        assert (await client.get(ORDERS)).json()["orders"] == [reply.json()]
        async with client.services.sessions() as session:
            row = await session.scalar(select(AuditRow).where(AuditRow.action == "order.modify"))
            assert row is not None and row.before is not None and row.after is not None
            assert '"quantity":10' in row.before and '"quantity":20' in row.after
            copy = await session.scalar(select(PaperOrderRow))
            assert copy is not None and copy.quantity == 20
            types = list(await session.scalars(select(OutboxRow.type)))
            assert types.count("OrderModified") == 1
        assert (await verify(client.services.sessions)).ok


async def test_a_refused_change_leaves_the_order_waiting(start: Start) -> None:
    async with start() as client:
        order = await _waiting(client)
        path = f"{ORDERS}/{order['id']}"
        big = await client.patch(path, json={"quantity": 5000})
        assert code(big) == (409, "conflict")
        assert "limit for one order" in big.json()["error"]["message"]
        assert "waits as it was" in big.json()["error"]["message"]
        for wrong in ({}, {"quantity": 0}, {"quantity": True}, {"price": -1}, {"side": "SELL"}):
            assert code(await client.patch(path, json=wrong)) == (422, "invalid_request"), wrong
        for wrong in ({"trigger_price": 100}, {"price": None}):
            assert code(await client.patch(path, json=wrong)) == (422, "invalid_request"), wrong
        assert (await client.get(ORDERS)).json()["orders"] == [order]
        gone = await client.patch(f"{ORDERS}/none", json={"quantity": 5})
        assert code(gone) == (404, "not_found")
        await client.delete(path)
        assert code(await client.patch(path, json={"quantity": 5})) == (409, "conflict")


async def test_a_stop_refuses_a_change(start: Start) -> None:
    async with start() as client:
        order = await _waiting(client)
        await client.post(STATE, json={"state": "HALTED", "reason": "Lunch"})
        reply = await client.patch(f"{ORDERS}/{order['id']}", json={"quantity": 5})
        assert code(reply) == (409, "conflict")
        (shown,) = (await client.get(ORDERS)).json()["orders"]
        assert (shown["status"], shown["quantity"]) == ("CANCELLED", 10)


async def test_a_change_and_a_cancel_at_once_have_one_outcome(start: Start) -> None:
    async with start() as client:
        for number in range(4):
            order = await _waiting(client, client_order_id=f"race-{number}")
            path = f"{ORDERS}/{order['id']}"
            changed, cancelled = await asyncio.gather(
                client.patch(path, json={"quantity": 20}), client.delete(path)
            )
            assert cancelled.status_code == 200
            assert changed.status_code in (200, 409)
            left = next(
                o for o in (await client.get(ORDERS)).json()["orders"] if o["id"] == order["id"]
            )
            assert left == cancelled.json()
            assert left["status"] == "CANCELLED"
            assert left["quantity"] == (20 if changed.status_code == 200 else 10)


async def test_a_change_and_a_fill_at_once_have_one_outcome(start: Start) -> None:
    """The close fills it with the old numbers and the change is refused, or the other way round."""
    async with start() as client:
        order = await _waiting(client, order_type="MARKET", price=None)
        path = f"{ORDERS}/{order['id']}"
        changing = asyncio.create_task(client.patch(path, json={"quantity": 3}))
        await client.next_session()
        changed = await changing

        async def is_saved() -> bool:  # core books what new prices fill a moment later
            account = (await client.get(ACCOUNT)).json()
            return bool(account["orders"] == (await client.get(ORDERS)).json()["orders"])

        await until(is_saved)
        account = (await client.get(ACCOUNT)).json()
        (left,) = account["orders"]
        if changed.status_code == 200:
            assert (left["status"], left["quantity"]) in (("COMPLETE", 3), ("OPEN", 3))
        else:
            assert code(changed) == (409, "conflict")
            assert (left["status"], left["quantity"]) == ("COMPLETE", 10)
        held = [p["quantity"] for p in account["positions"]]
        assert held == ([left["filled_quantity"]] if left["filled_quantity"] else [])


async def test_two_processes_change_one_order(connect: Connect) -> None:
    async with connect() as one, connect() as two:
        order = await _waiting(one)
        path = f"{ORDERS}/{order['id']}"
        replies = await asyncio.gather(
            *(c.patch(path, json={"quantity": n}) for n, c in enumerate([one, two] * 4, start=20))
        )
        assert {r.status_code for r in replies} == {200}
        (left,) = (await two.get(ORDERS)).json()["orders"]
        assert left["quantity"] in range(20, 28)
        async with one.services.sessions() as session:
            query = select(DomainEventRow.payload).where(DomainEventRow.type == "OrderModified")
            steps = list(await session.scalars(query.order_by(DomainEventRow.seq)))
        # Each began from what the one before left, so none was lost.
        numbers = [10, *(s["order"]["quantity"] for s in steps)]
        assert [s["before"]["quantity"] for s in steps] == numbers[:-1]
        assert numbers[-1] == left["quantity"]


# --- resetting --------------------------------------------------------------------------------


async def test_a_reset_starts_again_and_keeps_the_history(start: Start) -> None:
    async with start() as client:
        first = (await client.post(ORDERS, json={**ORDER, "quantity": 10})).json()
        await client.next_session()
        assert (await client.next_session())["positions"]
        waiting = await _waiting(client, client_order_id="second")
        reply = await client.post(RESET, json=AGAIN)
        assert reply.status_code == 200, reply.text
        account = reply.json()
        assert (account["cash"], account["equity"]) == ("250000.50",) * 2
        assert account["starting_cash"] == "250000.50"
        assert (account["positions"], account["orders"]) == ([], [])
        assert (account["trading_state"], account["synthetic"]) == ("ACTIVE", True)
        assert account["reset_at"] is not None

        history = (await client.get(ORDERS)).json()["orders"]
        assert [(o["id"], o["status"]) for o in history] == [
            (waiting["id"], "CANCELLED"),
            (first["id"], "COMPLETE"),
        ]
        assert history[0]["reason_code"] == "ACCOUNT_RESET"
        curve = (await client.get(PERFORMANCE)).json()
        assert [p["equity"] for p in curve["points"]] == ["250000.50"]

        async with client.services.sessions() as session:
            row = await session.scalar(select(AuditRow).where(AuditRow.action == "trading.reset"))
            assert row is not None and row.reason == "A new plan"
            types = list(await session.scalars(select(DomainEventRow.type)))
            assert types[-1] == "AccountReset"
            assert "OrderFilled" in types and "SessionStarted" in types
        assert (await verify(client.services.sessions)).ok
        safety = (await client.get("/api/v1/audit?kind=safety")).json()["entries"]
        assert "trading.reset" in [entry["action"] for entry in safety]

        await client.post(ORDERS, json={**ORDER, "client_order_id": "third"})
        account = await client.next_session()
        assert [p["quantity"] for p in account["positions"]] == [1]
        curve = (await client.get(PERFORMANCE)).json()
        assert curve["points"][0]["equity"] == "250000.50"
        assert curve["points"][-1]["equity"] == account["equity"]
        assert (await client.get("/readyz")).status_code == 200


async def test_the_order_tables_agree_after_a_change_and_a_reset(
    through_core: Any, core: CoreProcess
) -> None:
    async with through_core() as client:
        await client.post(ORDERS, json={**ORDER, "quantity": 10})
        await client.next_session()
        order = await _waiting(client, client_order_id="second")
        await client.patch(f"{ORDERS}/{order['id']}", json={"quantity": 20, "price": "101.50"})
        async with client.services.sessions() as session:
            row = await session.get(OrderRow, order["id"])
            assert row is not None
            assert (row.quantity, row.limit_price) == (20, Decimal("101.50"))
        assert (await client.post(RESET, json=AGAIN)).status_code == 200
        await client.post(ORDERS, json={**ORDER, "client_order_id": "third"})
        await client.next_session()

        async def both_are_booked() -> bool:
            async with client.services.sessions() as session:
                report = await examine(session, core.core.paper.account_id)
            assert report.ok, report.differences
            return report.fills == 2

        await until(both_are_booked)  # core books what new prices fill a moment later


async def test_a_fill_during_the_check_of_the_books_is_no_difference(
    through_core: Any, core: CoreProcess, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check reads the account first and its ledger later, but both as of one moment."""
    account_id = core.core.paper.account_id
    read_ledger = reconcile._ledger

    async with through_core() as client:

        async def is_booked() -> bool:
            async with client.services.sessions() as session:
                return await session.scalar(select(FillRow.id)) is not None

        async def after_a_fill(*arguments: Any) -> Any:
            PROVIDER.next_session()
            with suppress(TimeoutError):  # it may also have to wait until the check is over
                await until(is_booked, 1)
            return await read_ledger(*arguments)

        await client.post(ORDERS, json=ORDER)
        with monkeypatch.context() as patch:
            patch.setattr(reconcile, "_ledger", after_a_fill)
            async with client.services.sessions() as session:
                report = await examine(session, account_id)
        assert report.ok, report.differences
        await until(is_booked)


async def test_a_reset_of_an_account_that_never_traded(start: Start) -> None:
    async with start() as client:
        account = (await client.post(RESET, json=AGAIN)).json()
        assert (account["cash"], account["starting_cash"]) == ("250000.50", "250000.50")
        async with client.services.sessions() as session:
            assert (await examine(session, client.services.paper.account_id)).ok


async def test_a_reset_leaves_a_stop_and_the_limits(start: Start) -> None:
    async with start() as client:
        limits = (await client.get(ACCOUNT)).json()["limits"]
        lower = {"limits": {**limits, "max_quantity": 5}, "reason": "Smaller"}
        limits = (await client.post(LIMITS, json=lower)).json()["limits"]
        await client.post(STATE, json={"state": "HALTED", "reason": "Lunch"})
        account = (await client.post(RESET, json=AGAIN)).json()
        assert (account["trading_state"], account["trading_state_reason"]) == ("HALTED", "Lunch")
        assert account["limits"] == limits


@pytest.mark.parametrize(
    "wrong",
    [
        {"starting_cash": 9_999},
        {"starting_cash": 100_000_001},
        {"starting_cash": "20000.001"},
        {"starting_cash": "NaN"},
        {"starting_cash": True},
        {"starting_cash": None},
        {"reason": "  "},
    ],
)
async def test_what_a_reset_does_not_take(client: Client, wrong: dict[str, Any]) -> None:
    reply = await client.post(RESET, json=AGAIN | wrong)
    assert code(reply) == (422, "invalid_request")


async def test_only_an_admin_who_just_signed_in_resets(start: Start) -> None:
    token = "a-test-token-" + "x" * 32
    async with start(harness_password=PASSWORD, harness_api_token=token) as owner:
        await owner.post("/api/v1/session", json={"password": PASSWORD}, headers=OWN)
        owner.headers.update(OWN)
        for name, role in (("asha", "admin"), ("ravi", "trader")):
            person = {"name": name, "role": role, "password": PASSWORD, "temporary": False}
            assert (await owner.post("/api/v1/users", json=person)).status_code == 201
        ravi = client_for(owner)
        ravi.headers.update(OWN)
        await ravi.post("/api/v1/session", json={"name": "ravi", "password": PASSWORD})
        order = await _waiting(ravi)
        changed = await ravi.patch(f"{ORDERS}/{order['id']}", json={"quantity": 5})
        assert changed.status_code == 200
        assert code(await ravi.post(RESET, json=AGAIN)) == (403, "forbidden")
        script = client_for(owner)
        script.headers["Authorization"] = f"Bearer {token}"
        assert code(await script.post(RESET, json=AGAIN)) == (403, "forbidden")
        for who in (
            Caller("token", role=Role.ADMIN, fresh=True),
            Caller("session", role=Role.ADMIN, fresh=True, conversation="c1"),
            Caller("session", role=Role.TRADER, fresh=True),
        ):  # whatever route or tool came to call it
            with acting_as(who), pytest.raises(ApiError) as refused:
                await owner.services.paper.reset(Decimal(50_000), "x")
            assert refused.value.status == 403
        await ravi.delete("/api/v1/session")
        await age(owner, created_at=timedelta(minutes=6))
        assert code(await owner.post(RESET, json=AGAIN)) == (403, "fresh_login_required")
        assert (await owner.get(ACCOUNT)).json()["cash"] == "1000000.00"
