"""The monthly AI budget of an organisation, and the plan and limits that an operator sets."""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import uuid4

import httpx
import pytest
from api_support import Client, Connect, ScriptedModel, Step, client_for
from harness_api.billing import Meter
from harness_api.billing.ai import AiBudgetUsed, AiMeter
from harness_api.context import Caller, acting_as
from harness_research import LimitReached
from langchain_core.messages import HumanMessage
from test_organisations import BETA, OWN, PASSWORD, SETTINGS, sign_in, two

CHAT = "/api/v1/chat"
ASK = {"conversation_id": None, "message": "How is the market?"}
PLAN = "/api/v1/platform/organisations/beta/plan"


async def operator_of(client: Client) -> Client:
    """The settings password signs in whoever runs the server."""
    found = client_for(client)
    assert await sign_in(found, None, PASSWORD) == 204
    found.headers.update(OWN)
    return found


async def ai_cost(client: Client) -> dict[str, Any]:
    usage = (await client.get("/api/v1/billing")).json()["usage"]
    return dict(next(one for one in usage if one["meter"] == "ai_cost"))


async def test_an_answer_costs_what_its_tokens_cost(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("Quiet.", tokens=1000)])
    async with connect(model, ai_input_usd_per_million=2, ai_output_usd_per_million=12) as client:
        assert "event: done" in (await client.post(CHAT, json=ASK)).text
        assert await ai_cost(client) == {
            **{"meter": "ai_cost", "used": 2000, "limit": None, "own_limit": False},
            "monthly": True,
        }


async def test_a_call_that_the_provider_refuses_costs_nothing(connect: Connect) -> None:
    async with connect(ScriptedModel(steps=[RuntimeError("no")])) as client:
        assert "event: error" in (await client.post(CHAT, json=ASK)).text
        assert (await ai_cost(client))["used"] == 0


async def test_past_the_budget_no_call_is_made_and_the_other_goes_on(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("One.", tokens=10), Step("Two.", tokens=10)])
    async with two(connect, model=model) as (first, other):
        operator = await operator_of(first)
        # Room for less than one call can cost: refused inside the turn, before the model is asked.
        assert (await operator.put(PLAN, json={"limits": {"ai_cost": 1}})).status_code == 200
        reply = await other.post(CHAT, json=ASK)
        assert "AI budget" in reply.text and "event: error" in reply.text
        assert model.seen == []
        # Nothing left: refused before a message is counted.
        await operator.put(PLAN, json={"limits": {"ai_cost": 0}})
        refused = await other.post(CHAT, json=ASK)
        assert (refused.status_code, refused.json()["error"]["code"]) == (403, "plan_limit")
        assert (await other.post(CHAT, json={**ASK, "message": "/help"})).status_code == 200
        assert "event: done" in (await first.post(CHAT, json=ASK)).text
        assert len(model.seen) == 1


async def test_calls_side_by_side_can_not_pass_the_budget_together(client: Client) -> None:
    billing = client.services.billing
    await billing.set_for_customer(limits={Meter.AI_COST: 250})
    meter = AiMeter(billing, input_usd=0, output_usd=1, most_output=100)

    async def start() -> None:
        await meter.on_chat_model_start({}, [[HumanMessage("Hi")]], run_id=uuid4())

    done = await asyncio.gather(*(start() for _ in range(5)), return_exceptions=True)
    refused = [error for error in done if error is not None]
    assert len(refused) == 3
    assert all(isinstance(error, AiBudgetUsed) for error in refused)
    # Research ends its use of the model with these words, as for a limit of its own.
    assert isinstance(refused[0], LimitReached) and str(refused[0]) == "this month's AI budget"


async def test_only_an_operator_sets_the_plan_and_both_logs_say_so(connect: Connect) -> None:
    async with two(connect, billing_provider="sample") as (first, other):
        for admin in (first, other):
            assert (await admin.get(PLAN)).status_code == 403
            assert (await admin.put(PLAN, json={"plan": "business"})).status_code == 403
        operator = await operator_of(first)
        view = (
            await operator.put(
                PLAN, json={"plan": "business", "limits": {"alerts": None, "seats": 1}}
            )
        ).json()
        assert (view["plan"]["key"], view["status"]) == ("business", "active")
        found = {one["meter"]: (one["limit"], one["own_limit"]) for one in view["usage"]}
        assert found["alerts"] == (None, True) and found["seats"] == (1, True)
        assert found["backtests"] == (view["plan"]["limits"]["backtests"], False)
        assert (await other.get("/api/v1/billing")).json()["plan"]["key"] == "business"
        assert (await first.get("/api/v1/billing")).json()["plan"]["key"] == "trial"

        person = {"name": "ravi", "role": "viewer", "password": PASSWORD, "temporary": False}
        assert (await other.post("/api/v1/users", json=person)).status_code == 403
        assert (await first.post("/api/v1/users", json=person)).is_success

        seen = (await other.get("/api/v1/audit")).json()["entries"]
        assert "plan.set" in {entry["action"] for entry in seen}
        platform = (await operator.get("/api/v1/platform/activity")).json()["entries"][0]
        assert (platform["action"], platform["organisation"]) == ("organisation.plan", "beta")

        # An empty list takes the customer's own limits away again.
        view = (await operator.put(PLAN, json={"limits": {}})).json()
        assert not any(one["own_limit"] for one in view["usage"])


@pytest.mark.parametrize(
    "body", [{}, {"limits": {"seats": -1}}, {"limits": {"cars": 1}}, {"plan": "gold"}]
)
async def test_a_plan_that_makes_no_sense_is_refused(connect: Connect, body: Any) -> None:
    async with two(connect, billing_provider="sample") as (first, _):
        operator = await operator_of(first)
        reply: httpx.Response = await operator.put(PLAN, json=body)
        assert reply.status_code == 422


async def test_without_plans_an_operator_can_still_set_limits(connect: Connect) -> None:
    async with connect(**SETTINGS) as client:
        operator = await operator_of(client)
        mine = PLAN.replace("beta", "default")
        assert (await operator.put(mine, json={"plan": "team"})).status_code == 409
        view = (await operator.put(mine, json={"limits": {"backtests": 0}})).json()
        assert view["plan"]["key"] == "unlimited"
        refused = await operator.post("/api/v1/research/backtests", json={"strategy": "momentum"})
        assert refused.json()["error"]["code"] == "plan_limit"


async def test_active_alerts_count_for_each_organisation(connect: Connect) -> None:
    async with two(connect, live_sample_ticks_per_second=5) as (first, other):
        operator = await operator_of(first)
        await operator.put(PLAN, json={"limits": {"alerts": 1}})
        level = {"kind": "price_level", "side": "above", "level": "0.05"}

        async def add(client: Client) -> int:
            spec = {"name": "One", "instrument_id": "NSE:ZELQORA", "trigger": level}
            sent = {"arguments": spec}
            return (await client.post("/api/v1/tools/create_alert", json=sent)).status_code

        assert [await add(first) for _ in range(3)] == [200] * 3
        assert [await add(other) for _ in range(2)] == [200, 403]
        with acting_as(Caller(organisation_id=BETA)):
            assert await first.services.billing.active_alerts() == 1
