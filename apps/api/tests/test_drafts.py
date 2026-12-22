from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

from api_support import PROVIDER, Client, Connect
from harness.testing import SessionClock
from harness_api.audit import Audit
from harness_api.context import Caller, set_caller
from harness_api.db import OrderDraftRow, create_engine, create_sessions, migrate
from harness_api.http import ApiError
from harness_api.paper import PaperService
from sqlalchemy import select, update

ORDER = {"symbol": "ZELQORA", "side": "BUY", "quantity": 2}
DRAFTS = "/api/v1/paper/drafts"


async def draft(client: Client, **changes: Any) -> dict[str, Any]:
    body = {"arguments": {**ORDER, **changes}}
    reply = await client.post("/api/v1/tools/draft_paper_order", json=body)
    assert reply.status_code == 200, reply.text
    return dict(reply.json()["data"]["draft"])


async def account(client: Client) -> dict[str, Any]:
    return dict((await client.get("/api/v1/paper/account")).json())


async def test_many_confirms_place_one_order(client: Client) -> None:
    made = await draft(client, client_order_id="chosen-by-the-model")
    assert set(made) == {"id", "ticket", "estimated_value", "estimated_charges", "expires_at"}
    assert made["ticket"]["client_order_id"] == f"draft-{made['id']}"
    replies = await asyncio.gather(
        *(client.post(f"{DRAFTS}/{made['id']}/confirm") for _ in range(20))
    )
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
    made = await services[0].drafts.create(
        {"ticket": ORDER, "estimated_value": 1, "estimated_charges": 1}
    )
    placed = await asyncio.gather(*(services[i % 2].confirm(made["id"]) for i in range(12)))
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
    reply = await client.post(f"{DRAFTS}/{late['id']}/confirm")
    assert (reply.status_code, reply.json()["error"]["code"]) == (410, "draft_expired")

    unwanted = await draft(client)
    for _ in range(2):
        assert (await client.delete(f"{DRAFTS}/{unwanted['id']}")).status_code == 204
    reply = await client.post(f"{DRAFTS}/{unwanted['id']}/confirm")
    assert (reply.status_code, reply.json()["error"]["code"]) == (410, "draft_dismissed")

    assert (await client.post(f"{DRAFTS}/none/confirm")).status_code == 404
    assert (await client.delete(f"{DRAFTS}/none")).status_code == 404
    assert (await account(client))["orders"] == []


async def test_risk_is_checked_again_at_confirm(client: Client) -> None:
    made = await draft(client)
    await client.post("/api/v1/paper/kill-switch", json={"engaged": True, "reason": "Stop"})
    order = (await client.post(f"{DRAFTS}/{made['id']}/confirm")).json()
    assert (order["status"], order["reason_code"]) == ("REJECTED", "TRADING_HALTED")
    refused = await client.post("/api/v1/tools/draft_paper_order", json={"arguments": ORDER})
    assert refused.status_code == 400 and "stopped" in refused.json()["error"]["message"]


async def test_a_failed_save_keeps_the_draft(client: Client, monkeypatch: Any) -> None:
    made = await draft(client)

    async def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(PaperService, "_write_audit", broken)
        assert (await client.post(f"{DRAFTS}/{made['id']}/confirm")).status_code == 500
    assert (await account(client))["orders"] == []
    assert (await client.post(f"{DRAFTS}/{made['id']}/confirm")).json()["status"] == "OPEN"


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
        await client.services.paper.confirm(made["id"])
    except ApiError as error:
        assert error.status == 403
    else:
        raise AssertionError
