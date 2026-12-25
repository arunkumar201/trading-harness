from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from api_support import PROVIDER, Client, Connect, FakeWorldMonitor
from harness.paper import OrderTicket
from harness.testing import SessionClock
from harness.tools import Effect
from harness_api.audit import Audit
from harness_api.context import Caller, set_caller
from harness_api.db import OrderDraftRow, create_engine, create_sessions, migrate
from harness_api.drafts import draft_hash
from harness_api.http import ApiError
from harness_api.paper import PaperService
from sqlalchemy import select, update

ORDER = {"symbol": "ZELQORA", "side": "BUY", "quantity": 2}
DRAFTS = "/api/v1/paper/drafts"
OURS = {"Origin": "http://localhost"}


async def draft(client: Client, **changes: Any) -> dict[str, Any]:
    body = {"arguments": {**ORDER, **changes}}
    reply = await client.post("/api/v1/tools/draft_paper_order", json=body)
    assert reply.status_code == 200, reply.text
    return dict(reply.json()["data"]["draft"])


async def confirm(client: Client, made: dict[str, Any], **how: Any) -> httpx.Response:
    body = {"draft_hash": made["draft_hash"]}
    return await client.post(f"{DRAFTS}/{made['id']}/confirm", json=body, **how)


async def account(client: Client) -> dict[str, Any]:
    return dict((await client.get("/api/v1/paper/account")).json())


async def test_the_list_has_only_what_still_waits_for_a_person(client: Client) -> None:
    async def listed() -> list[dict[str, Any]]:
        reply = await client.get(DRAFTS)
        assert reply.status_code == 200 and reply.json()["synthetic"] is True, reply.text
        return list(reply.json()["drafts"])

    assert await listed() == []
    late, placed, unwanted = [await draft(client, quantity=n) for n in (1, 2, 3)]
    waiting = await draft(client, order_type="LIMIT", price=105)
    async with client.services.sessions.begin() as session:
        expired = datetime.now(UTC) - timedelta(seconds=1)
        row = OrderDraftRow.id == late["id"]
        await session.execute(update(OrderDraftRow).where(row).values(expires_at=expired))
    assert (await confirm(client, placed)).status_code == 200
    assert (await client.delete(f"{DRAFTS}/{unwanted['id']}")).status_code == 204

    [shown] = await listed()
    assert set(shown) == set(waiting)
    assert (shown["id"], shown["draft_hash"]) == (waiting["id"], waiting["draft_hash"])
    assert shown["ticket"] == waiting["ticket"]
    for money in ("estimated_value", "estimated_charges"):
        assert Decimal(shown[money]) == Decimal(waiting[money])
    ends = [datetime.fromisoformat(d["expires_at"]) for d in (shown, waiting)]
    assert ends[0] == ends[1]
    # What the list shows is enough to confirm it, and nothing more is needed.
    assert (await confirm(client, shown)).status_code == 200
    assert await listed() == []


async def test_many_confirms_place_one_order(client: Client) -> None:
    made = await draft(client, client_order_id="chosen-by-the-model")
    estimates = {"estimated_value", "estimated_charges"}
    assert set(made) == {"id", "ticket", "draft_hash", "expires_at", *estimates}
    assert made["ticket"]["client_order_id"] == f"draft-{made['id']}"
    replies = await asyncio.gather(*(confirm(client, made) for _ in range(20)))
    assert {r.status_code for r in replies} == {200}
    assert len({r.json()["id"] for r in replies}) == 1
    now = await client.next_session()
    assert len(now["orders"]) == 1 and now["positions"][0]["quantity"] == 2
    assert (await client.delete(f"{DRAFTS}/{made['id']}")).status_code == 409


async def test_two_processes_confirm_once(database_url: str) -> None:
    engines = [create_engine(database_url) for _ in range(2)]
    await migrate(engines[0])
    clock = SessionClock(PROVIDER)
    services = [
        PaperService(create_sessions(e), PROVIDER, Audit("test"), clock=clock) for e in engines
    ]
    for service in services:
        await service.recover()
    set_caller(Caller("session"))
    made = await services[0].drafts.create(
        {"ticket": ORDER, "estimated_value": 1, "estimated_charges": 1}
    )
    seen = (made["id"], made["draft_hash"])
    placed = await asyncio.gather(*(services[i % 2].confirm(*seen) for i in range(12)))
    assert len({order.id for order in placed}) == 1
    assert len((await services[1].snapshot()).orders) == 1
    for engine in engines:
        await engine.dispose()


async def test_expired_dismissed_and_unknown(client: Client) -> None:
    late = await draft(client)
    async with client.services.sessions.begin() as session:
        expires = await session.scalar(select(OrderDraftRow.expires_at))
        assert expires is not None
        await session.execute(update(OrderDraftRow).values(expires_at=expires - timedelta(hours=1)))
    reply = await confirm(client, late)
    assert (reply.status_code, reply.json()["error"]["code"]) == (410, "draft_expired")

    unwanted = await draft(client)
    for _ in range(2):
        assert (await client.delete(f"{DRAFTS}/{unwanted['id']}")).status_code == 204
    reply = await confirm(client, unwanted)
    assert (reply.status_code, reply.json()["error"]["code"]) == (410, "draft_dismissed")

    assert (await confirm(client, {**unwanted, "id": "none"})).status_code == 404
    assert (await client.delete(f"{DRAFTS}/none")).status_code == 404
    assert (await account(client))["orders"] == []


async def test_risk_is_checked_again_at_confirm(client: Client) -> None:
    made = await draft(client)
    await client.post("/api/v1/paper/kill-switch", json={"engaged": True, "reason": "Stop"})
    order = (await confirm(client, made)).json()
    assert (order["status"], order["reason_code"]) == ("REJECTED", "TRADING_HALTED")
    refused = await client.post("/api/v1/tools/draft_paper_order", json={"arguments": ORDER})
    assert refused.status_code == 400 and "stopped" in refused.json()["error"]["message"]


async def test_an_order_over_a_limit_is_refused_at_confirm(client: Client) -> None:
    made = await draft(client)  # fine under the limits of that moment
    limits = {**(await account(client))["limits"], "max_quantity": 1}
    body = {"limits": limits, "reason": "Smaller orders"}
    assert (await client.post("/api/v1/paper/limits", json=body)).status_code == 200
    order = (await confirm(client, made)).json()
    assert (order["status"], order["reason_code"]) == ("REJECTED", "MAX_QUANTITY")
    assert order["reason"]
    after = await client.next_session()
    assert after["positions"] == [] and [o["status"] for o in after["orders"]] == ["REJECTED"]


@pytest.mark.parametrize(
    "change",
    [
        {"quantity": 200},
        {"symbol": "ANOTHER"},
        {"side": "SELL"},
        {"price": 106.0},
        {"order_type": "SL", "trigger_price": 104.0},
    ],
)
async def test_a_draft_that_changed_after_it_was_shown_is_not_placed(
    client: Client, change: dict[str, Any]
) -> None:
    shown = await draft(client, order_type="LIMIT", price=105)
    async with client.services.sessions.begin() as session:
        await session.execute(update(OrderDraftRow).values(ticket={**shown["ticket"], **change}))
    reply = await confirm(client, shown)
    assert (reply.status_code, reply.json()["error"]["code"]) == (409, "draft_changed")
    assert "not the order you were shown" in reply.json()["error"]["message"]
    assert (await account(client))["orders"] == []


async def test_a_change_between_the_look_and_the_claim_is_caught(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown = await draft(client)
    look = client.services.paper.drafts.look

    async def look_then_change(*arguments: str) -> Any:
        seen = await look(*arguments)
        async with client.services.sessions.begin() as session:
            changed = {**shown["ticket"], "quantity": 200}
            await session.execute(update(OrderDraftRow).values(ticket=changed))
        return seen

    monkeypatch.setattr(client.services.paper.drafts, "look", look_then_change)
    assert (await confirm(client, shown)).json()["error"]["code"] == "draft_changed"
    async with client.services.sessions() as session:
        assert await session.scalar(select(OrderDraftRow.status)) == "OPEN"
    assert (await account(client))["orders"] == []


async def test_a_changed_trigger_price_is_not_placed(client: Client) -> None:
    shown = await draft(client, order_type="SL", price=110, trigger_price=108)
    async with client.services.sessions.begin() as session:
        changed = {**shown["ticket"], "trigger_price": 109.0}
        await session.execute(update(OrderDraftRow).values(ticket=changed))
    assert (await confirm(client, shown)).json()["error"]["code"] == "draft_changed"
    assert (await account(client))["orders"] == []


async def test_a_placed_draft_answers_only_to_the_hash_that_placed_it(client: Client) -> None:
    made, other = await draft(client), await draft(client, quantity=3)
    order = (await confirm(client, made)).json()
    reply = await confirm(client, {**made, "draft_hash": other["draft_hash"]})
    assert (reply.status_code, reply.json()["error"]["code"]) == (409, "draft_changed")
    assert (await confirm(client, made)).json()["id"] == order["id"]
    assert len((await account(client))["orders"]) == 1


async def test_a_draft_that_expires_during_the_confirm_is_not_placed(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = await draft(client)
    look = client.services.paper.drafts.look

    async def look_then_wait(*arguments: str) -> Any:
        seen = await look(*arguments)
        async with client.services.sessions.begin() as session:
            past = datetime.now(UTC) - timedelta(seconds=1)
            await session.execute(update(OrderDraftRow).values(expires_at=past))
        return seen

    monkeypatch.setattr(client.services.paper.drafts, "look", look_then_wait)
    assert (await confirm(client, made)).json()["error"]["code"] == "draft_expired"
    assert (await account(client))["orders"] == []


async def test_the_hash_covers_the_account_and_the_order(client: Client) -> None:
    made, same, other = [await draft(client, quantity=n) for n in (2, 2, 3)]
    assert made["draft_hash"] == same["draft_hash"] != other["draft_hash"]
    ticket = OrderTicket.model_validate(made["ticket"])
    account_id = client.services.paper.account_id
    assert made["draft_hash"] == draft_hash(account_id, ticket) != draft_hash("another", ticket)


async def test_confirm_needs_a_hash(client: Client) -> None:
    made = await draft(client)
    url = f"{DRAFTS}/{made['id']}/confirm"
    for body in (None, {}, {"draft_hash": ""}):
        assert (await client.post(url, json=body)).status_code == 422
    assert (await account(client))["orders"] == []


async def test_only_a_person_at_our_own_page_confirms(connect: Connect) -> None:
    password, token = "a long test password", "t" * 32
    async with connect(harness_password=password, harness_api_token=token) as client:
        script = {"Authorization": f"Bearer {token}"}
        tool, body = "/api/v1/tools/draft_paper_order", {"arguments": ORDER}
        made = (await client.post(tool, json=body, headers=script)).json()["data"]["draft"]
        assert (await confirm(client, made)).status_code == 401
        refused = await confirm(client, made, headers=script)
        assert refused.status_code == 403 and "Only a person" in refused.text

        await client.post("/api/v1/session", json={"password": password}, headers=OURS)
        # The script's draft is the script's, so the person asks for one of their own.
        made = (await client.post(tool, json=body, headers=OURS)).json()["data"]["draft"]
        for headers in ({}, {"Origin": "https://elsewhere.test"}):
            assert (await confirm(client, made, headers=headers)).status_code == 403
        assert (await confirm(client, made, headers=OURS)).json()["status"] == "OPEN"


async def test_no_tool_can_confirm(connect: Connect) -> None:
    async with connect(worldmonitor=FakeWorldMonitor()) as client:
        tools = client.services.registry.tools()
    verbs = {"confirm", "place", "approve", "accept", "submit", "execute"}
    for tool in tools:
        assert not verbs & set(tool.name.split("_")), tool.name
        fields = set(tool.input_model.model_fields)
        assert not {f for f in fields if "draft" in f or "hash" in f}, tool.name
    # A new tool that changes something must be added here by hand.
    changing = {tool.name for tool in tools if tool.effect is not Effect.READ}
    research = {"start_research", "cancel_research"}
    alerts = {"create_alert", "set_alert_enabled", "delete_alert", "mark_notifications_read"}
    assert changing == {"draft_paper_order", "cancel_paper_order", *research, *alerts}


async def test_a_failed_save_keeps_the_draft(client: Client, monkeypatch: Any) -> None:
    made = await draft(client)

    async def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(PaperService, "_write_audit", broken)
        assert (await confirm(client, made)).status_code == 500
    assert (await account(client))["orders"] == []
    assert (await confirm(client, made)).json()["status"] == "OPEN"


async def test_an_order_cannot_use_a_drafts_key(client: Client) -> None:
    made = await draft(client)
    clash = {**ORDER, "quantity": 9, "client_order_id": f"draft-{made['id']}"}
    assert (await client.post("/api/v1/paper/orders", json=clash)).status_code == 422


async def test_the_draft_remembers_its_conversation(connect: Connect) -> None:
    async with connect() as client:
        events = await client.ask("/sell ZELQORA 1")
        assert "ZELQORA" in str(events)  # refused: nothing is held
        events = await client.ask("/buy ZELQORA 1")
        async with client.services.sessions() as session:
            (row,) = (await session.scalars(select(OrderDraftRow))).all()
        assert row.conversation_id == events[0][1]["id"] and row.status == "OPEN"


async def test_confirm_refuses_the_chat(client: Client) -> None:
    made = await draft(client)
    set_caller(Caller("session", fresh=True, conversation="c1"))
    try:
        await client.services.paper.confirm(made["id"], made["draft_hash"])
    except ApiError as error:
        assert error.status == 403
    else:
        raise AssertionError
