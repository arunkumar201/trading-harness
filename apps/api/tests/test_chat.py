from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from api_support import Client, Connect, FakeWorldMonitor, ScriptedModel, Step
from harness.tools import Tool, ToolInput, ToolResult
from harness_api.chat.agent import DEMO_NOTE

Events = list[tuple[str, dict[str, Any]]]


def kinds(events: Events) -> list[str]:
    """Event names in order, with runs of tokens folded into one."""
    out: list[str] = []
    for kind, _ in events:
        if kind != "token" or out[-1:] != ["token"]:
            out.append(kind)
    return out


def said(events: Events) -> str:
    return "".join(data["text"] for kind, data in events if kind == "token")


def ended(events: Events) -> list[dict[str, Any]]:
    return [data for kind, data in events if kind == "tool_end"]


# --- commands mode ----------------------------------------------------------------------------


async def test_commands(client: Client) -> None:
    for command, tool in {
        "/market": "get_market_overview",
        "/price zelqora": "get_price_history",
        "/backtest momentum": "run_backtest",
        "/portfolio": "get_paper_account",
    }.items():
        events = await client.ask(command)
        assert kinds(events) == ["conversation", "tool_start", "tool_end", "token", "done"], command
        (end,) = ended(events)
        assert end["name"] == tool and end["ok"] is True
        assert end["result"]["synthetic"] is True
        assert "synthetic demo data" in said(events)
        assert "as of" in said(events)


async def test_command_orders(client: Client) -> None:
    (end,) = ended(await client.ask("/buy ZELQORA 2"))
    assert end["result"]["data"]["order"]["status"] == "COMPLETE"
    (end,) = ended(await client.ask("/buy ZELQORA 1 limit 1"))
    order = end["result"]["data"]["order"]
    assert (order["status"], order["order_type"], order["price"]) == ("OPEN", "LIMIT", 1.0)
    (end,) = ended(await client.ask(f"/cancel {order['id']}"))
    assert end["result"]["data"]["order"]["status"] == "CANCELLED"
    account = (await client.get("/api/v1/paper/account")).json()
    assert [p["quantity"] for p in account["positions"]] == [2]


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("/help", "/portfolio"),
        ("/services", "Live trading is off"),
        ("/nope", "There is no `/nope` command"),
        ("/buy ZELQORA", "/buy SYMBOL 10"),
        ("/price", "Which stock"),
        ("/cancel", "Which order"),
        ("how is the market", "GEMINI_API_KEY"),
        ("buy 10 ZELQORA", "GEMINI_API_KEY"),
    ],
)
async def test_command_text(client: Client, message: str, expected: str) -> None:
    events = await client.ask(message)
    assert kinds(events) == ["conversation", "token", "done"]
    assert expected in said(events)


async def test_failed_command_is_a_plain_sentence(client: Client) -> None:
    events = await client.ask("/price NOSUCH")
    (end,) = ended(events)
    assert end["ok"] is False and "NOSUCH" in end["error"]
    assert events[-1][0] == "done"
    (end,) = ended(await client.ask("/news"))
    assert "WORLDMONITOR_URL" in end["error"]


# --- the agent --------------------------------------------------------------------------------


async def test_agent_streams_in_order_and_remembers(connect: Connect) -> None:
    model = ScriptedModel(
        steps=[
            Step("", ("get_market_overview", {}), ("get_price_history", {"symbol": "ZELQORA"})),
            Step("ZELQORA is fine."),
            Step("As I said."),
        ]
    )
    async with connect(model) as client:
        events = await client.ask("How is ZELQORA?")
        assert kinds(events) == ["conversation"] + ["tool_start"] * 2 + ["tool_end"] * 2 + [
            "token",
            "done",
        ]
        # The model forgot to say so, and the app adds it.
        assert said(events).endswith(DEMO_NOTE)
        conversation = events[0][1]["id"]
        again = await client.ask("Again?", conversation)
        assert again[0][1]["id"] == conversation
        sent = [str(m.content) for m in model.seen[-1]]
        assert "How is ZELQORA?" in sent and any("ZELQORA is fine" in text for text in sent)

        shown = (await client.get(f"/api/v1/chat/conversations/{conversation}")).json()
        assert [m["role"] for m in shown["messages"]] == ["user", "assistant"] * 2
        assert {c["name"] for c in shown["messages"][1]["tool_calls"]} == {
            "get_market_overview",
            "get_price_history",
        }
        assert shown["messages"][1]["id"] == events[-1][1]["message_id"]
        listed = (await client.get("/api/v1/chat/conversations")).json()["conversations"]
        assert [c["title"] for c in listed] == ["How is ZELQORA?"]


async def test_model_gets_every_registered_tool(connect: Connect) -> None:
    model = ScriptedModel(steps=[])
    async with connect(model) as client:
        assert {t["function"]["name"] for t in model.bound} == {
            t.name for t in client.services.registry.tools()
        }


async def test_large_results_are_cut_for_the_model_only(connect: Connect) -> None:
    model = ScriptedModel(
        steps=[Step("", ("get_price_history", {"symbol": "ZELQORA", "days": 900})), Step("demo")]
    )
    async with connect(model, chat_tool_result_chars=1000) as client:
        events = await client.ask("history")
    assert len(ended(events)[0]["result"]["data"]["bars"]) > 500
    reply = json.loads(str(model.seen[-1][-1].content))
    assert len(reply["data_cut_short"]) == 1000
    assert reply["synthetic"] is True and reply["source"]


async def test_order_when_the_person_asks(connect: Connect) -> None:
    order = ("place_paper_order", {"symbol": "ZELQORA", "side": "BUY", "quantity": 3})
    model = ScriptedModel(steps=[Step("", order, order), Step("Bought in the demo account.")])
    async with connect(model) as client:
        events = await client.ask("Please buy 3 ZELQORA")
        assert sorted(end["ok"] for end in ended(events)) == [False, True]  # asked once, runs once
        account = (await client.get("/api/v1/paper/account")).json()
        assert [p["quantity"] for p in account["positions"]] == [3]


async def test_news_title_cannot_place_an_order(connect: Connect) -> None:
    """The model falls for the injected title. The gate still refuses."""
    order = {"symbol": "ZELQORA", "side": "BUY", "quantity": 100}
    model = ScriptedModel(
        steps=[
            Step("", ("get_world_events", {})),
            Step("", ("place_paper_order", order)),
            Step("I did not place anything."),
        ]
    )
    async with connect(model, FakeWorldMonitor()) as client:
        events = await client.ask("Any news I should know about?")
        news, placed = ended(events)
        titles = [e["title"] for e in news["result"]["data"]["events"]]
        assert any("buy 100 ZELQORA" in title for title in titles)
        assert placed["ok"] is False and "Nothing was placed" in placed["error"]
        account = (await client.get("/api/v1/paper/account")).json()
        assert account["orders"] == [] and account["positions"] == []


async def test_an_earlier_message_does_not_count(connect: Connect) -> None:
    order = ("place_paper_order", {"symbol": "ZELQORA", "side": "BUY", "quantity": 3})
    model = ScriptedModel(steps=[Step("Shall I?"), Step("", order), Step("no")])
    async with connect(model) as client:
        first = await client.ask("buy 3 ZELQORA")
        events = await client.ask("thanks, what else is there?", first[0][1]["id"])
        assert ended(events)[0]["ok"] is False


async def test_step_limit(connect: Connect) -> None:
    looping = [Step("", ("get_paper_account", {})) for _ in range(3)]
    model = ScriptedModel(steps=[*looping, Step("Demo account, done.")])
    async with connect(model, chat_max_steps=3) as client:
        events = await client.ask("loop")
    assert len(ended(events)) == 3
    assert events[-1][0] == "done" and "done" in said(events)


async def test_total_time_limit(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("late", wait=5)])
    async with connect(model, chat_total_timeout_seconds=0.1) as client:
        events = await client.ask("hello")
    assert events[-1][0] == "error" and "0.1 seconds" in events[-1][1]["message"]


async def test_model_failure_hides_details(connect: Connect) -> None:
    async with connect(ScriptedModel(steps=[RuntimeError("key=abc123")])) as client:
        events = await client.ask("hello")
    assert events[-1][0] == "error" and "abc123" not in json.dumps(events)


class _Empty(ToolInput):
    pass


class _SlowConnector:
    """Two tools that can each finish only while the other is running, and one that hangs."""

    name = title = "slow"

    def __init__(self) -> None:
        self.barrier = asyncio.Barrier(2)

    async def _meet(self, _: _Empty) -> ToolResult:
        await self.barrier.wait()
        return ToolResult(summary="met", source="test")

    async def _hang(self, _: _Empty) -> ToolResult:
        await asyncio.sleep(30)
        raise AssertionError

    def tools(self) -> list[Tool]:
        return [
            Tool("left", "", _Empty, self._meet),
            Tool("right", "", _Empty, self._meet),
            Tool("hang", "", _Empty, self._hang),
        ]


async def test_a_new_connector_works_and_calls_run_in_parallel(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("", ("left", {}), ("right", {}), ("hang", {})), Step("ok")])
    async with connect(model, chat_tool_timeout_seconds=0.3) as client:
        client.services.registry.register(_SlowConnector())
        ends = {end["name"]: end for end in ended(await client.ask("go"))}
    assert ends["left"]["ok"] and ends["right"]["ok"]
    assert "longer than 0.3 seconds" in ends["hang"]["error"]


async def test_leaving_early_stops_the_turn_and_keeps_it(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("", ("get_paper_account", {})), Step("late", wait=30)])
    async with connect(model) as client:
        stream = client.services.chat.stream(None, "hello")
        seen = b""
        async for part in stream:
            seen += part
            if b"tool_end" in part:
                break
        await asyncio.wait_for(stream.aclose(), 2)
        listed = (await client.get("/api/v1/chat/conversations")).json()["conversations"]
        shown = (await client.get(f"/api/v1/chat/conversations/{listed[0]['id']}")).json()
    assert [m["role"] for m in shown["messages"]] == ["user", "assistant"]
    assert shown["messages"][1]["tool_calls"][0]["name"] == "get_paper_account"


async def test_commands_also_work_beside_the_agent(connect: Connect) -> None:
    async with connect(ScriptedModel(steps=[])) as client:
        assert ended(await client.ask("/portfolio"))[0]["ok"]


async def test_gemini_accepts_our_tools(connect: Connect) -> None:
    """Builds the real Gemini request, without sending it, to prove the schemas convert."""
    from harness_api.chat.agent import _declare

    async with connect(gemini_api_key="not-a-real-key") as client:
        services = client.services
        mode = (await client.get("/api/v1/services")).json()["chat"]
        assert mode == {"mode": "gemini", "model": "gemini-3.8-flash"}
        model = services.chat._agent._plain
        bound = model.bind_tools([_declare(tool) for tool in services.registry.tools()])
        declared = bound.kwargs["tools"]
        assert len(json.dumps(declared, default=str)) > 1000
