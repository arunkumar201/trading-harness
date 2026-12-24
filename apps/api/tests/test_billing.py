"""Plans: what each organisation may use, what is counted, and what an installation without plans
notices of it, which is nothing."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from api_support import Client, Connect, client_for
from harness_api.billing import Meter
from harness_api.billing.plans import OFFERED, PLANS
from harness_api.context import Role
from harness_api.db import SubscriptionRow, UsageRow
from sqlalchemy import update
from test_organisations import two

PASSWORD = "correct horse battery"
OWN = {"Origin": "http://localhost"}
BILLING = "/api/v1/billing"
CHAT = "/api/v1/chat"
HELP = {"conversation_id": None, "message": "/help"}
TRIAL = PLANS["trial"].limits


async def usage(client: Client) -> dict[str, tuple[int | None, int | None]]:
    view = (await client.get(BILLING)).json()
    return {one["meter"]: (one["used"], one["limit"]) for one in view["usage"]}


async def set_used(client: Client, meter: Meter, used: int) -> None:
    """After something was counted, so that the row is there."""
    async with client.services.sessions.begin() as session:
        await session.execute(
            update(UsageRow).where(UsageRow.meter == meter.value).values(used=used)
        )


async def end_trial(client: Client) -> None:
    async with client.services.sessions.begin() as session:
        await session.execute(
            update(SubscriptionRow).values(trial_ends_at=datetime(2020, 1, 1, tzinfo=UTC))
        )


def person(name: str) -> dict[str, Any]:
    return {"name": name, "role": "viewer", "password": PASSWORD, "temporary": False}


async def test_without_plans_nothing_is_limited_and_everything_counted(client: Client) -> None:
    view = (await client.get(BILLING)).json()
    assert view["plan"]["key"] == "unlimited"
    assert view["plans"] == []
    assert view["provider"] is None
    assert {one["limit"] for one in view["usage"]} == {None}
    assert (await client.post(CHAT, json=HELP)).status_code == 200
    assert (await usage(client))["assistant_messages"] == (1, None)
    refused = await client.post(f"{BILLING}/plan", json={"plan": "team"})
    assert refused.status_code == 409


def test_no_price_is_made_up() -> None:
    assert [plan.price for plan in OFFERED] == [None] * len(OFFERED)


async def test_a_new_customer_starts_a_trial_and_chooses_a_plan(connect: Connect) -> None:
    async with connect(billing_provider="sample") as client:
        view = (await client.get(BILLING)).json()
        assert (view["plan"]["key"], view["status"]) == ("trial", "trial")
        started = client.services.billing._clock()
        ends = datetime.fromisoformat(view["trial_ends_at"])
        assert abs(ends - started - timedelta(days=14)) < timedelta(minutes=1)
        assert view["provider"] == {"name": "Sample billing", "sample": True}

        changed = (await client.post(f"{BILLING}/plan", json={"plan": "team"})).json()
        assert (changed["plan"]["key"], changed["status"]) == ("team", "active")
        assert changed["trial_ends_at"] is None
        for again in ("team", "trial", "unlimited"):
            refused = await client.post(f"{BILLING}/plan", json={"plan": again})
            assert refused.status_code == 409, again
        entry = (await client.get("/api/v1/audit?kind=system")).json()["entries"][0]
        assert entry["action"] == "plan.change"


async def test_messages_past_the_plan_are_refused_also_all_at_once(connect: Connect) -> None:
    async with connect(billing_provider="sample", chat_per_minute=100) as client:
        chat = (await client.post(CHAT, json=HELP)).text
        assert "conversation" in chat
        limit = TRIAL[Meter.ASSISTANT_MESSAGES] or 0
        await set_used(client, Meter.ASSISTANT_MESSAGES, limit - 2)
        replies = await asyncio.gather(*(client.post(CHAT, json=HELP) for _ in range(6)))
        assert sorted(reply.status_code for reply in replies) == [200, 200, 403, 403, 403, 403]
        error = next(r for r in replies if r.status_code == 403).json()["error"]
        assert error["code"] == "plan_limit"
        assert error["message"].startswith("This month's 100 assistant messages are used up.")
        assert (await usage(client))["assistant_messages"] == (limit, limit)


async def test_deleting_a_chat_gives_nothing_back(connect: Connect) -> None:
    async with connect(billing_provider="sample") as client:
        await client.post(CHAT, json=HELP)
        chats = (await client.get("/api/v1/chat/conversations")).json()["conversations"]
        await client.delete(f"/api/v1/chat/conversations/{chats[0]['id']}")
        assert (await usage(client))["assistant_messages"][0] == 1


async def test_only_work_that_starts_is_counted(connect: Connect) -> None:
    async with connect(billing_provider="sample", research_in_api=False) as client:
        spec = {"strategy": "momentum"}
        for _ in range(2):  # the same one twice is one
            assert (await client.post("/api/v1/research/backtests", json=spec)).status_code == 202
        assert (await usage(client))["backtests"][0] == 1
        unknown = {"arguments": {"strategy": "momentum", "symbols": ["NOPE"]}}
        assert (await client.post("/api/v1/tools/run_backtest", json=unknown)).status_code == 400
        assert (await usage(client))["backtests"][0] == 1

        start = {"arguments": {"symbol": "ZELQORA"}}
        for _ in range(2):
            assert (await client.post("/api/v1/tools/start_research", json=start)).is_success
        assert (await usage(client))["research_runs"][0] == 1


async def test_a_full_plan_has_no_room_for_a_backtest_or_research(connect: Connect) -> None:
    async with connect(billing_provider="sample", research_in_api=False) as client:
        assert (
            await client.post("/api/v1/research/backtests", json={"strategy": "momentum"})
        ).is_success
        start = {"arguments": {"symbol": "ZELQORA"}}
        assert (await client.post("/api/v1/tools/start_research", json=start)).is_success
        for meter in (Meter.BACKTESTS, Meter.RESEARCH_RUNS):
            await set_used(client, meter, TRIAL[meter] or 0)
        other = {"strategy": "momentum", "lookback": 60}
        refused = [
            await client.post("/api/v1/research/backtests", json=other),
            await client.post("/api/v1/tools/run_backtest", json={"arguments": other}),
            await client.post(
                "/api/v1/tools/start_research",
                json={"arguments": {"symbol": "ZELQORA", "question": "And its debt?"}},
            ),
        ]
        assert [reply.status_code for reply in refused] == [403, 403, 403]
        assert {reply.json()["error"]["code"] for reply in refused} == {"plan_limit"}


async def test_seats(connect: Connect) -> None:
    async with connect(billing_provider="sample", harness_password=PASSWORD) as client:
        owner = client_for(client)
        owner.headers.update(OWN)
        assert (await owner.post("/api/v1/session", json={"password": PASSWORD})).is_success
        users = "/api/v1/users"
        assert (await owner.post(users, json=person("asha") | {"role": "admin"})).is_success
        for name in ("ravi", "meera"):
            assert (await owner.post(users, json=person(name))).status_code == 201
        full = await owner.post(users, json=person("kabir"))
        assert (full.status_code, full.json()["error"]["code"]) == (403, "plan_limit")
        assert "kabir" not in (await owner.get(users)).text

        assert (await owner.patch(f"{users}/meera", json={"disabled": True})).is_success
        assert (await owner.post(users, json=person("kabir"))).status_code == 201
        # Turning someone on takes a seat too. Any other change doesn't.
        back = await owner.patch(f"{users}/meera", json={"disabled": False})
        assert back.status_code == 403
        assert (await owner.patch(f"{users}/ravi", json={"role": "trader"})).is_success
        assert (await usage(owner))["seats"] == (3, 3)


async def test_a_link_to_join_needs_a_seat(connect: Connect) -> None:
    async with two(connect, billing_provider="sample") as (first, _):
        links, join = "/api/v1/invitations", "/api/v1/join"
        made = [await first.post(links, json={"role": "viewer"}) for _ in range(3)]
        answers = [
            await client_for(first).post(
                join, json={"secret": one.json()["secret"], "password": PASSWORD, "name": name}
            )
            for one, name in zip(made, ("ravi", "meera", "kabir"), strict=True)
        ]
        assert [answer.status_code for answer in answers] == [200, 200, 403]
        assert "Ask whoever sent you this link" in answers[2].text

        assert (await first.post(links, json={"role": "viewer"})).status_code == 403
        assert (await first.post("/api/v1/users/ravi/link", json={})).is_success  # a password
        # The one that was refused still works once there is room.
        assert (await first.delete("/api/v1/users/meera")).is_success
        body = {"secret": made[2].json()["secret"], "password": PASSWORD, "name": "kabir"}
        assert (await client_for(first).post(join, json=body)).status_code == 200


async def test_alerts(connect: Connect) -> None:
    async with connect(billing_provider="sample", live_sample_ticks_per_second=40) as client:

        async def run(tool: str, **arguments: Any) -> Any:
            return await client.post(f"/api/v1/tools/{tool}", json={"arguments": arguments})

        def alert(level: int) -> dict[str, Any]:
            trigger = {"kind": "price_level", "side": "above", "level": str(100_000 + level)}
            return {"name": f"a{level}", "instrument_id": "NSE:ZELQORA", "trigger": trigger}

        limit = TRIAL[Meter.ALERTS] or 0
        made = [await run("create_alert", **alert(level)) for level in range(limit)]
        assert all(reply.is_success for reply in made)
        assert (await run("create_alert", **alert(limit))).json()["error"]["code"] == "plan_limit"
        first = made[0].json()["data"]["alert"]["id"]
        assert (await run("set_alert_enabled", alert_id=first, enabled=False)).is_success
        assert (await run("create_alert", **alert(limit))).is_success
        assert (await run("set_alert_enabled", alert_id=first, enabled=True)).status_code == 403


async def test_after_the_trial_reading_and_trading_go_on(connect: Connect) -> None:
    async with connect(billing_provider="sample") as client:
        await client.get(BILLING)
        await end_trial(client)
        assert (await client.get(BILLING)).json()["status"] == "trial_ended"
        refused = await client.post(CHAT, json=HELP)
        assert (refused.status_code, refused.json()["error"]["code"]) == (403, "plan_limit")
        assert "Nothing was deleted" in refused.json()["error"]["message"]
        assert (await client.get("/api/v1/paper/account")).status_code == 200
        order = {"symbol": "ZELQORA", "side": "BUY", "quantity": 1, "order_type": "MARKET"}
        placed = await client.post("/api/v1/paper/orders", json=order | {"client_order_id": "a1"})
        assert placed.status_code == 200
        assert (await client.post(f"{BILLING}/plan", json={"plan": "team"})).is_success
        assert (await client.post(CHAT, json=HELP)).status_code == 200


async def test_a_plan_that_is_too_small_is_not_taken(connect: Connect, monkeypatch: Any) -> None:
    async with connect(billing_provider="sample") as client:
        assert (await client.post(f"{BILLING}/plan", json={"plan": "business"})).is_success

        async def many() -> int:
            return 101

        monkeypatch.setattr(client.services.billing, "active_alerts", many)
        refused = await client.post(f"{BILLING}/plan", json={"plan": "team"})
        assert refused.status_code == 409
        assert "101 active alerts in use and room for 100" in refused.json()["error"]["message"]


async def test_a_change_that_the_provider_has_to_confirm(
    connect: Connect, monkeypatch: Any
) -> None:
    async with connect(billing_provider="sample") as client:

        async def later(*_: Any) -> bool:
            return False

        billing = client.services.billing
        monkeypatch.setattr(billing._provider, "change_plan", later)
        waiting = (await client.post(f"{BILLING}/plan", json={"plan": "team"})).json()
        assert waiting["plan"]["key"] == "trial"
        await billing.put_in_force(PLANS["team"])
        assert (await client.get(BILLING)).json()["plan"]["key"] == "team"


async def test_each_organisation_has_a_plan_and_counts_of_its_own(connect: Connect) -> None:
    async with two(connect, billing_provider="sample") as (first, other):
        assert (await first.post(f"{BILLING}/plan", json={"plan": "team"})).is_success
        await first.post(CHAT, json=HELP)
        assert (await other.get(BILLING)).json()["plan"]["key"] == "trial"
        assert (await usage(other))["assistant_messages"] == (0, 100)
        assert (await usage(other))["seats"] == (1, 3)
        assert (await usage(other))["alerts"][0] == 0


@pytest.mark.parametrize("role", [Role.VIEWER, Role.TRADER])
async def test_only_an_admin_sees_the_plan(connect: Connect, role: Role) -> None:
    async with connect(harness_password=PASSWORD) as client:
        users = client.services.logins.users
        await users.add("asha", Role.ADMIN, PASSWORD)
        await users.add("ravi", role, PASSWORD)
        ravi = client_for(client)
        ravi.headers.update(OWN)
        body = {"name": "ravi", "password": PASSWORD}
        assert (await ravi.post("/api/v1/session", json=body)).status_code == 204
        assert (await ravi.get(BILLING)).status_code == 403
        assert (await ravi.post(f"{BILLING}/plan", json={"plan": "team"})).status_code == 403
