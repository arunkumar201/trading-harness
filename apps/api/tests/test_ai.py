"""The AI behind its switches: chat and research on and off, the timeline, the caps and the cost."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from api_support import Client, Connect, ScriptedModel, Step, read_events
from harness_api.ai.ledger import CapReached, Ledger, Prices, paid_by
from harness_api.billing import Meter
from harness_api.billing.ai import AiMeter
from harness_api.context import Caller, acting_as
from harness_api.db import create_engine, create_sessions, migrate
from harness_api.integrations.switches import Switches
from harness_api.settings import Settings
from harness_research.budget import LimitReached
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult, LLMResult
from langsmith.utils import get_env_var, tracing_is_enabled

URL = "/api/v1/integrations"
OPTIONS = "/api/v1/research/options"
USAGE = "/api/v1/admin/ai-usage"


async def change(client: Client, integration: str, **body: Any) -> dict[str, Any]:
    found = (await client.get(URL)).json()["integrations"]
    revision = next(one["revision"] for one in found if one["id"] == integration)
    reply = await client.patch(f"{URL}/{integration}", json={"revision": revision, **body})
    assert reply.status_code == 200, reply.text
    return cast(dict[str, Any], reply.json())


async def tool(client: Client, name: str, **arguments: Any) -> Any:
    return await client.post(f"/api/v1/tools/{name}", json={"arguments": arguments})


def said(events: list[tuple[str, dict[str, Any]]]) -> str:
    return "".join(str(data["text"]) for kind, data in events if kind == "token")


async def test_a_key_that_was_there_before_the_switch_keeps_the_ai_on(connect: Connect) -> None:
    async with connect(gemini_api_key="not-a-real-key") as client:
        on = {
            one["id"]: one["on"]
            for one in (await client.get(f"{URL}/summary")).json()["integrations"]
        }
        assert on["ai_chat"] and on["ai_research"] and not on["research_committee"]
        assert (await client.get("/api/v1/services")).json()["chat"]["mode"] == "gemini"
    async with connect() as client:
        chat = (await client.get("/api/v1/services")).json()["chat"]
        assert chat == {"mode": "commands", "model": None}
        body = (await client.get(OPTIONS)).json()
        assert body["model"] is None and [d["open"] for d in body["depths"]] == [True, False]


async def test_chat_goes_to_commands_and_back_without_a_restart(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("From the model."), Step("And again.")])
    async with connect(model) as client:
        assert "From the model" in said(await client.ask("hello"))
        await change(client, "ai_chat", enabled=False)
        assert (await client.get("/api/v1/services")).json()["chat"]["mode"] == "commands"
        assert "From the model" not in said(await client.ask("hello")) and len(model.seen) == 1
        await change(client, "ai_chat", enabled=True)
        assert "And again" in said(await client.ask("hello"))


async def test_chat_off_ends_an_answer_that_is_being_written(connect: Connect) -> None:
    quote = ("get_quote", {"symbol": "ZELQORA"})
    model = ScriptedModel(steps=[Step("Let me look.", quote), Step("Too late.", wait=30)])
    async with connect(model) as client:
        asking = asyncio.create_task(client.ask("hello"))
        async with asyncio.timeout(10):
            while len(model.seen) < 2:  # noqa: ASYNC110 - the model has no event to wait on
                await asyncio.sleep(0.02)
            await change(client, "ai_chat", enabled=False)
            events = await asking
        assert events[-1][0] == "error" and "AI chat was switched off" in events[-1][1]["message"]
        assert "Let me look" in said(events)
        # The kept chat says so too, and the next question goes to the commands.
        chat = await client.get(f"/api/v1/chat/conversations/{events[0][1]['id']}")
        assert "AI chat was switched off" in chat.json()["messages"][-1]["content"]
        assert "No AI model" in said(await client.ask("hello"))


async def test_research_off_refuses_a_start_and_keeps_reports(connect: Connect) -> None:
    async with connect() as client:
        started = (await tool(client, "start_research", symbol="ZELQORA")).json()["data"]
        run_id = started["run_id"]
        stream = await client.get(f"/api/v1/research/runs/{run_id}/events")
        events = read_events(stream.text)
        runs = [data["status"] for kind, data in events if kind == "run"]
        steps = [(data["step"], data["state"]) for kind, data in events if kind == "step"]
        assert runs[-1] == "done"
        assert {name for name, _ in steps} == {
            *("price", "market", "company", "news", "risk", "strategy", "forecast", "review")
        }
        assert ("price", "done") in steps and steps[-1] == ("review", "done")

        await change(client, "ai_research", enabled=False)
        offered = {one["name"] for one in (await client.get("/api/v1/tools")).json()["tools"]}
        assert "start_research" not in offered and "get_research_report" in offered
        refused = await tool(client, "start_research", symbol="ZELQORA")
        assert (
            refused.status_code == 400 and "Whoever runs this server can turn it on" in refused.text
        )
        report = (await tool(client, "get_research_report", run_id=run_id)).json()["data"]
        assert report["status"] == "done" and report["claims"]
        # Someone who comes back later sees the whole timeline.
        again = read_events((await client.get(f"/api/v1/research/runs/{run_id}/events")).text)
        assert [k for k, _ in again].count("step") == len(steps)
        assert (await client.get("/api/v1/research/runs/nosuch/events")).status_code == 404


async def test_the_committee_needs_its_own_switch_and_a_key(connect: Connect) -> None:
    async with connect() as client:
        refused = await tool(client, "start_research", symbol="ZELQORA", depth="committee")
        assert refused.status_code == 400 and "committee is switched off" in refused.text
        test = (await client.post(f"{URL}/research_committee/test", json={})).json()
        assert test["ok"] is False and "GEMINI_API_KEY" in test["detail"]
        view = await change(client, "research_committee", enabled=True)
        assert view["state"] == "needs_setup"
        options = (await client.get(OPTIONS)).json()["depths"][1]
        # It is on, so telling them to turn it on would send them the wrong way.
        assert options["open"] is False and "needs an AI model" in options["reason"]
    async with connect(gemini_api_key="not-a-real-key", research_in_api=False) as client:
        await change(client, "research_committee", settings={"rounds": 2, "max_cost_usd": 0.4})
        options = (await client.get(OPTIONS)).json()["depths"][1]
        assert options["open"] and options["rounds"] == 2 and options["max_cost_usd"] == 0.4
        started = await tool(client, "start_research", symbol="ZELQORA", depth="committee")
        assert started.status_code == 200, started.text
        runs = (await tool(client, "list_research_runs")).json()["data"]["runs"]
        assert runs[0]["depth"] == "committee"


async def test_a_cap_stops_the_chat_with_a_sentence_and_the_screen_shows_the_cost(
    connect: Connect,
) -> None:
    model = ScriptedModel(steps=[Step("One.", tokens=1000), RuntimeError("down"), Step("Two.")])
    async with connect(model) as client:
        assert "One." in said(await client.ask("hello"))
        await client.ask("hello")  # fails, and costs nothing
        usage = (await client.get(USAGE)).json()
        (row,) = usage["rows"]
        assert (row["name"], row["feature"], row["calls"], row["failed"]) == (
            *("App owner", "chat", 2, 1),
        )
        assert row["input_tokens"] == 1000 and row["cost_usd"] == 0.002
        chat = next(one for one in usage["features"] if one["feature"] == "chat")
        assert chat["month_usd"] == 0.002 and chat["monthly_cap_usd"] == 50

        await change(client, "ai_chat", settings={"daily_usd_per_person": 0.01})
        answer = said(await client.ask("hello"))
        assert "spending limit for the assistant today is used up" in answer
        assert len(model.seen) == 2


class Whole(ScriptedModel):
    """Answers a whole reply at once, for the test button."""

    def _generate(self, messages: list[BaseMessage], *_: Any, **__: Any) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage("ok"))])


async def test_the_test_button_asks_the_model_and_counts_it(connect: Connect) -> None:
    async with connect(Whole(steps=[])) as client:
        reply = (await client.post(f"{URL}/ai_chat/test", json={})).json()
        assert reply["ok"] is True and "fraction of a cent" in reply["detail"]
        assert (await client.get(USAGE)).json()["rows"][0]["calls"] == 1
        reply = (await client.post(f"{URL}/research_committee/test", json={})).json()
        assert reply["ok"] is True
        rows = (await client.get(USAGE)).json()["rows"]
        assert {row["feature"]: row["calls"] for row in rows} == {"chat": 1, "committee": 1}
        await change(client, "research_committee", settings={"monthly_usd": 0})
        reply = (await client.post(f"{URL}/research_committee/test", json={})).json()
        assert reply["ok"] is False and "spending limit" in reply["detail"]


@pytest.fixture
async def ledger(database_url: str, tmp_path: Path) -> Any:
    engine = create_engine(database_url)
    await migrate(engine)
    sessions = create_sessions(engine)
    settings = Settings(database_url=database_url)
    prices = Prices(Decimal(2), Decimal(10))
    yield Ledger(sessions, Switches("api", sessions, settings), prices, "fake")
    await engine.dispose()


async def test_calls_side_by_side_cannot_pass_a_cap(ledger: Ledger) -> None:
    # Each could cost $0.30, and a person has $2 a day.
    asked = [ledger.reserve("chat", "ann", 50_000, 20_000) for _ in range(12)]
    results = await asyncio.gather(*asked, return_exceptions=True)
    tickets = [one for one in results if isinstance(one, str)]
    assert len(tickets) == 6
    assert all(isinstance(one, CapReached) for one in results if not isinstance(one, str))
    for ticket in tickets:
        await ledger.settle(ticket, 1000, 0)  # it cost far less, so there is room again
    assert await ledger.reserve("chat", "ann", 50_000, 20_000)
    assert await ledger.reserve("chat", "ben", 50_000, 20_000)
    assert await ledger.reserve("research", "ann", 50_000, 20_000)


async def test_the_cap_of_the_month_is_for_each_organisation(ledger: Ledger) -> None:
    # 26 people at $1.90 would pass the $50 of one organisation.
    for person in range(26):
        await ledger.reserve("chat", f"p{person}", 950_000, 0)
    with pytest.raises(CapReached, match="This month's"):
        await ledger.reserve("chat", "one-more", 950_000, 0)
    with acting_as(Caller(organisation_id="other")):
        assert (await ledger.month())["chat"] == 0
        assert await ledger.reserve("chat", "one-more", 950_000, 0)
        assert [line.owner for line in await ledger.lines(1)] == ["one-more"]
    assert "one-more" not in {line.owner for line in await ledger.lines(1)}


async def test_a_run_is_paid_by_the_person_who_asked_and_stops_at_the_cap(client: Client) -> None:
    ledger, billing = client.services.ledger, client.services.billing
    meter = AiMeter(billing, input_usd=2, output_usd=10, most_output=150_000, ledger=ledger)
    ledger.prices = Prices(Decimal(2), Decimal(10))

    async def ask() -> UUID:
        call = uuid4()
        await meter.on_chat_model_start({}, [[HumanMessage("")]], run_id=call)  # $1.50
        return call

    with paid_by("committee", "ann"):
        call = await ask()
        with pytest.raises(LimitReached, match="a spending limit"):
            await ask()
    # The model gave no count, so the estimate stays, in both counts.
    await meter.on_llm_end(LLMResult(generations=[]), run_id=call)
    (line,) = await ledger.lines(1)
    assert (line.owner, line.feature, line.cost_micros) == ("ann", "committee", 1_500_002)
    assert line.day == datetime.now(UTC).strftime("%Y-%m-%d")
    assert await budget_used(client) == 1_500_002
    with paid_by("committee", "ann"), pytest.raises(LimitReached):  # for them, not for another
        await ask()
    with paid_by("committee", "ben"):
        await ask()


async def budget_used(client: Client) -> int:
    usage = (await client.get("/api/v1/billing")).json()["usage"]
    return int(next(one["used"] for one in usage if one["meter"] == "ai_cost"))


async def test_the_caps_and_the_budget_count_the_same_calls_once(connect: Connect) -> None:
    steps = [Step("One.", tokens=1000), RuntimeError("down"), Step("Two.", tokens=500)]
    async with connect(ScriptedModel(steps=steps)) as client:
        for _ in steps:
            await client.ask("hello")
        await change(client, "ai_chat", settings={"daily_usd_per_person": 0.01})
        assert "spending limit" in said(await client.ask("hello"))  # and gives back what it held
        usage = (await client.get(USAGE)).json()
        assert sum(row["cost_usd"] for row in usage["rows"]) == pytest.approx(0.003)
        assert usage["budget_used_usd"] == 0.003 and usage["budget_usd"] is None
        assert await budget_used(client) == 3000


async def test_research_does_not_start_when_the_budget_is_used_up(connect: Connect) -> None:
    async with connect(ScriptedModel(steps=[])) as client:
        await client.services.billing.set_for_customer(limits={Meter.AI_COST: 0})
        refused = await tool(client, "start_research", symbol="ZELQORA")
        assert (refused.status_code, refused.json()["error"]["code"]) == (403, "plan_limit")
        assert (await client.get(USAGE)).json()["budget_usd"] == 0


async def test_prompts_go_to_no_tracing_service(
    connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "true")
    get_env_var.cache_clear()
    async with connect():
        assert tracing_is_enabled() is False


async def test_the_timeline_leaves_out_the_researchers_that_were_not_ticked(
    connect: Connect,
) -> None:
    async with connect() as client:
        started = await tool(client, "start_research", symbol="ZELQORA", researchers=["news"])
        run_id = started.json()["data"]["run_id"]
        events = read_events((await client.get(f"/api/v1/research/runs/{run_id}/events")).text)
        listed = next(data["steps"] for kind, data in events if kind == "run")
        assert listed == ["price", "news", "risk", "review"]
