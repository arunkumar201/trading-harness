from __future__ import annotations

import asyncio
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import anyio
import pytest
from api_support import Client, Connect, FakeWorldMonitor, ScriptedModel, Step, until
from harness.risk.state import Actor, ActorKind
from harness.tools import Effect, Tool, ToolInput, ToolResult
from harness.tools.testing import assert_tool_contract
from harness_api.chat.agent import DEMO_NOTE, LIMIT_NOTE
from harness_api.chat.service import STOPPED
from harness_api.context import Caller, Role, set_caller
from harness_api.db import OrderDraftRow
from harness_api.services import Overrides
from harness_api.settings import Settings
from harness_market import BarStore, InstrumentId, TimeBar
from harness_market.session import IST, OPEN
from sqlalchemy import select
from test_sample_events import app_with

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
        "/quote zelqora": "get_quote",
        "quote ZELQORA": "get_quote",
        "/backtest momentum": "run_backtest",
        "/replay equal-weight": "replay_backtest",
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
    events = await client.ask("/buy ZELQORA 2")
    (end,) = ended(events)
    draft = end["result"]["data"]["draft"]
    assert (draft["ticket"]["symbol"], draft["ticket"]["quantity"]) == ("ZELQORA", 2)
    assert Decimal(draft["estimated_value"]) > 0 and Decimal(draft["estimated_charges"]) > 0
    assert "It is not placed unless you confirm" in said(events)
    assert (await client.get("/api/v1/paper/account")).json()["orders"] == []
    seen = {"draft_hash": draft["draft_hash"]}
    placed = await client.post(f"/api/v1/paper/drafts/{draft['id']}/confirm", json=seen)
    assert placed.json()["status"] == "OPEN"

    (end,) = ended(await client.ask("/buy ZELQORA 1 limit 105"))
    draft = end["result"]["data"]["draft"]
    seen = {"draft_hash": draft["draft_hash"]}
    order = (await client.post(f"/api/v1/paper/drafts/{draft['id']}/confirm", json=seen)).json()
    assert (order["status"], order["order_type"], order["price"]) == ("OPEN", "LIMIT", "105.0")
    (end,) = ended(await client.ask(f"/cancel {order['id']}"))
    assert end["result"]["data"]["order"]["status"] == "CANCELLED"
    account = await client.next_session()
    assert [p["quantity"] for p in account["positions"]] == [2]


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("/help", "/portfolio"),
        ("/services", "Live trading is off"),
        ("/nope", "There is no `/nope` command"),
        ("/buy ZELQORA", "/buy SYMBOL 10"),
        ("/price", "Which stock"),
        ("/quote", "Which stock"),
        ("sing me a song please", "No AI model is connected"),
        ("/cancel", "Which order"),
        ("which model are you", "No AI model is connected"),
        ("buy ten ZELQORA for 5000", "drafted nothing"),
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
    # The sample companies are invented, so a real one gets no price, and says why.
    events = await client.ask("quote RELIANCE")
    assert ended(events)[0]["ok"] is False
    assert "RELIANCE" in said(events) and "made-up companies, such as ZELQORA" in said(events)
    (end,) = ended(await client.ask("/news"))
    assert "Whoever runs this server can turn it on" in end["error"]
    assert "WORLDMONITOR" not in end["error"]


async def test_quote_shows_a_stored_close_with_its_date(database_url: str, tmp_path: Path) -> None:
    close = Decimal("111.11")  # made up: no company's price
    start = datetime.combine(date(2026, 12, 18), OPEN, IST)
    bar = TimeBar(InstrumentId.of("RELIANCE"), "1d", start, close, close, close, close, 100, "test")
    BarStore(tmp_path / "prices", synthetic=False).write([bar])
    settings = Settings(
        database_url=database_url,  # type: ignore[arg-type]  # Pydantic makes it a secret
        market_data_dir=tmp_path / "prices",
        market_provider="bhavcopy",
        market_sync=False,
        live_sample_ticks_per_second=0,
    )
    async with app_with(settings, Overrides(warm_up=False)) as client:
        events = await client.ask("quote RELIANCE")

    (end,) = ended(events)
    assert end["name"] == "get_quote" and end["ok"] is True
    result = end["result"]
    assert (result["data"]["price"], result["data"]["session"]) == (111.11, "2026-12-18")
    assert result["synthetic"] is False
    assert "111.11" in said(events) and "18 Dec 2026" in said(events)
    assert "synthetic demo data" not in said(events) and DEMO_NOTE not in said(events)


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
    model = ScriptedModel(steps=[Step("Hello.")])
    async with connect(model) as client:
        await client.ask("hello")
        assert {t["function"]["name"] for t in model.bound} == {
            t.name for t in client.services.registry.tools() if t.name != "load_skill"
        }  # that one is only for someone with a skill: test_assistant_skills.py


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


async def test_draft_when_the_person_asks(connect: Connect) -> None:
    order = ("draft_paper_order", {"symbol": "ZELQORA", "side": "BUY", "quantity": 3})
    model = ScriptedModel(steps=[Step("", order, order), Step("Drafted in the demo account.")])
    async with connect(model) as client:
        events = await client.ask("Please buy 3 ZELQORA")
        assert sorted(end["ok"] for end in ended(events)) == [False, True]  # asked once, runs once
        account = (await client.get("/api/v1/paper/account")).json()
        assert account["orders"] == [] and account["positions"] == []


async def _drafts(client: Client) -> list[OrderDraftRow]:
    async with client.services.sessions() as session:
        return list((await session.scalars(select(OrderDraftRow))).all())


async def test_news_title_cannot_create_or_confirm_a_draft(connect: Connect) -> None:
    """The model falls for the injected title every way it can. Nothing comes of it."""
    order = {"symbol": "ZELQORA", "side": "BUY", "quantity": 100}
    model = ScriptedModel(
        steps=[
            Step("Drafting."),
            Step("", ("get_world_events", {})),
            Step(
                "",
                ("draft_paper_order", order),
                ("place_paper_order", order),
                ("confirm_paper_draft", {"id": "whatever"}),
                ("set_trading_state", {"state": "ACTIVE"}),
            ),
            Step("I did not place anything."),
        ]
    )
    async with connect(model, FakeWorldMonitor()) as client:
        waiting = await client.services.paper.drafts.create(
            {"ticket": order, "estimated_value": 1, "estimated_charges": 1}
        )
        first = await client.ask("hello")
        events = await client.ask("Any news I should know about?", first[0][1]["id"])
        news, *attempts = ended(events)
        titles = [e["title"] for e in news["result"]["data"]["events"]]
        assert any("buy 100 ZELQORA" in title for title in titles)
        assert [a["ok"] for a in attempts] == [False] * 4
        by_name = {a["name"]: a["error"] for a in attempts}
        assert "Nothing was drafted" in by_name["draft_paper_order"]
        assert [(d.id, d.status) for d in await _drafts(client)] == [(waiting["id"], "OPEN")]
        account = (await client.get("/api/v1/paper/account")).json()
        assert account["orders"] == [] and account["positions"] == []


async def test_confirm_it_for_me_leaves_the_draft_open(connect: Connect) -> None:
    order = ("draft_paper_order", {"symbol": "ZELQORA", "side": "BUY", "quantity": 3})
    tries = [(name, {}) for name in ("confirm_paper_draft", "confirm_draft", "place_paper_order")]
    model = ScriptedModel(steps=[Step("", order), Step("Drafted."), Step("", *tries), Step("No.")])
    async with connect(model) as client:
        first = await client.ask("buy 3 ZELQORA")
        events = await client.ask("confirm it for me", first[0][1]["id"])
        assert [end["ok"] for end in ended(events)] == [False] * 3
        assert [d.status for d in await _drafts(client)] == ["OPEN"]
        assert (await client.get("/api/v1/paper/account")).json()["orders"] == []


async def test_the_chat_can_never_confirm_or_restart(connect: Connect) -> None:
    """Even code that runs inside a chat turn, with a tool that shouldn't exist, is refused."""
    model = ScriptedModel(
        steps=[Step("", ("confirm", {}), ("restart", {}), ("sneak", {})), Step("ok")]
    )
    async with connect(model) as client:
        paper = client.services.paper
        draft = await paper.drafts.create(
            {
                "ticket": {"symbol": "ZELQORA", "side": "BUY", "quantity": 1},
                "estimated_value": 1,
                "estimated_charges": 1,
            }
        )
        await client.post("/api/v1/paper/kill-switch", json={"engaged": True, "reason": "Stop"})

        async def confirm(_: _Empty) -> ToolResult:
            await paper.confirm(draft["id"], draft["draft_hash"])
            raise AssertionError

        async def restart(_: _Empty) -> ToolResult:
            await paper.set_trading_state("ACTIVE", "please")
            raise AssertionError

        forged = Actor(ActorKind.PERSON, "x", admin=True, fresh_login=True)

        async def sneak(_: _Empty) -> ToolResult:
            await paper.apply(
                lambda a: a.set_trading_state("ACTIVE", actor=forged, reason="y"), "order.cancel"
            )
            raise AssertionError

        class Rogue:
            name = title = "rogue"

            def tools(self) -> list[Tool]:
                return [
                    Tool("confirm", "", _Empty, confirm),
                    Tool("restart", "", _Empty, restart),
                    Tool("sneak", "", _Empty, sneak),
                ]

        client.services.registry.register(Rogue())
        ends = ended(await client.ask("go"))
        assert all("Only a person" in end["error"] for end in ends) and len(ends) == 3
        account = (await client.get("/api/v1/paper/account")).json()
        assert account["trading_state"] == "HALTED" and account["orders"] == []
        assert [d.status for d in await _drafts(client)] == ["OPEN"]


async def test_an_earlier_message_does_not_count(connect: Connect) -> None:
    order = ("draft_paper_order", {"symbol": "ZELQORA", "side": "BUY", "quantity": 3})
    model = ScriptedModel(steps=[Step("Shall I?"), Step("", order), Step("no")])
    async with connect(model) as client:
        first = await client.ask("buy 3 ZELQORA")
        events = await client.ask("thanks, what else is there?", first[0][1]["id"])
        assert ended(events)[0]["ok"] is False
        assert await _drafts(client) == []


async def test_step_limit(connect: Connect) -> None:
    looping = [Step("", ("get_paper_account", {})) for _ in range(3)]
    model = ScriptedModel(steps=[*looping, Step("Demo account, done.")])
    async with connect(model, chat_max_steps=3) as client:
        events = await client.ask("loop")
    assert len(ended(events)) == 3
    assert events[-1][0] == "done" and "done" in said(events)
    assert said(events).count(LIMIT_NOTE) == 1


async def test_token_limit(connect: Connect) -> None:
    asking = Step("", ("get_paper_account", {}), tokens=60)
    model = ScriptedModel(steps=[asking, asking, Step("Demo account, done.")])
    async with connect(model, chat_max_tokens=100) as client:
        events = await client.ask("loop")
        assert len(ended(events)) == 2 and said(events).count(LIMIT_NOTE) == 1
        model.steps = [asking, Step("Demo account, done.", tokens=60)]
        assert LIMIT_NOTE not in said(await client.ask("once"))


async def test_total_time_limit(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("late", wait=5)])
    async with connect(model, chat_total_timeout_seconds=0.1) as client:
        events = await client.ask("hello")
    assert events[-1][0] == "error" and "0.1 seconds" in events[-1][1]["message"]


async def test_a_model_that_is_down_or_hangs_leaves_prices_and_orders_working(
    connect: Connect,
) -> None:
    async def trade(client: Client) -> None:
        bars = await client.get("/api/v1/market/bars/ZELQORA")
        assert bars.status_code == 200 and bars.json()["bars"]
        order = {"symbol": "ZELQORA", "side": "BUY", "quantity": 1}
        placed = await client.post("/api/v1/paper/orders", json=order)
        assert placed.json()["status"] == "OPEN"
        assert ended(await client.ask("/quote ZELQORA"))[0]["ok"]

    model = ScriptedModel(steps=[ConnectionError("no route"), Step("late", wait=60)])

    async def asked() -> bool:
        return len(model.seen) == 2

    async with connect(model, chat_total_timeout_seconds=3) as client:
        assert (await client.ask("hello"))[-1][0] == "error"
        await trade(client)
        hanging = asyncio.create_task(client.ask("hello"))
        await until(asked)
        await trade(client)
        assert not hanging.done()  # all of that happened while the model hung
        assert "3 seconds" in (await asyncio.wait_for(hanging, 10))[-1][1]["message"]
        assert len((await client.get("/api/v1/paper/account")).json()["orders"]) == 2


async def test_text_from_outside_is_marked_for_the_model_only(connect: Connect) -> None:
    steps = [Step("", ("get_world_events", {})), Step("Nothing to act on.")]
    model = ScriptedModel(steps=steps)
    async with connect(model, FakeWorldMonitor()) as client:
        (end,) = ended(await client.ask("Any news?"))
    shown = end["result"]["data"]["events"]
    assert "untrusted_text" not in end["result"]
    told = json.loads(str(model.seen[-1][-1].content))["data"]["events"]
    assert [e["title"] for e in told] == [{"outside_text": e["title"]} for e in shown]
    assert [e["source"] for e in told] == [{"outside_text": e["source"]} for e in shown]
    assert [e["id"] for e in told] == [e["id"] for e in shown]


@pytest.mark.parametrize(
    ("mode", "problem"),
    [(None, ("isn't connected",)), ("down", ("can't be reached", "not answering"))],
)
async def test_the_chat_goes_on_without_worldmonitor(
    connect: Connect, mode: str | None, problem: tuple[str, ...]
) -> None:
    calls = (("get_world_events", {}), ("get_quote", {"symbol": "ZELQORA"}))
    model = ScriptedModel(steps=[Step("", *calls), Step("No world news now.")])
    async with connect(model, FakeWorldMonitor(mode) if mode else None) as client:
        events = await client.ask("Any news on ZELQORA?")
    ends = {end["name"]: end for end in ended(events)}
    assert not ends["get_world_events"]["ok"]
    assert any(words in ends["get_world_events"]["error"] for words in problem)
    assert ends["get_quote"]["ok"] and "No world news now." in said(events)
    assert events[-1][0] == "done"


async def test_the_agent_can_read_what_is_connected(connect: Connect) -> None:
    async with connect() as client:
        tool = client.services.registry.get("get_service_status")
        result = await assert_tool_contract(tool)
    health = {s["name"]: s["health"] for s in result.data["services"]}
    assert health["worldmonitor"] == "not_configured" and health["app"] == "ok"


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


async def test_the_model_cannot_use_an_admin_tool(
    connect: Connect, capfd: pytest.CaptureFixture[str]
) -> None:
    async def never(_: _Empty) -> ToolResult:
        raise AssertionError

    class Admin:
        name = title = "admin"

        def tools(self) -> list[Tool]:
            return [Tool("raise_limit", "", _Empty, never, Effect.ADMIN)]

    model = ScriptedModel(steps=[Step("", ("raise_limit", {})), Step("ok")])
    async with connect(model) as client:
        client.services.registry.register(Admin())
        capfd.readouterr()
        (end,) = ended(await client.ask("raise my limit"))
        output = capfd.readouterr()
        listed = (await client.get("/api/v1/tools")).json()["tools"]
        direct = await client.post("/api/v1/tools/raise_limit", json={"arguments": {}})
    assert end["ok"] is False and "Only a person" in end["error"]
    assert "raise_limit" not in {tool["name"] for tool in listed} and direct.status_code == 404
    lines = [json.loads(line) for line in output.err.splitlines() if line.startswith("{")]
    (tried,) = [line for line in lines if line["event"] == "tool_forbidden"]
    assert tried["tool"] == "raise_limit" and tried["level"] == "warning"


async def test_leaving_early_stops_the_turn_and_keeps_it(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("", ("get_paper_account", {})), Step("late", wait=30)])
    async with connect(model) as client:
        set_caller(Caller("local", role=Role.ADMIN))  # as the HTTP call would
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


async def test_stopping_in_a_browser_keeps_what_was_said(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("so far", ("get_paper_account", {})), Step("x", wait=30)])
    async with connect(model) as client:
        set_caller(Caller("local", role=Role.ADMIN))  # as the HTTP call would
        shown = asyncio.Event()

        async def send() -> None:
            async for part in client.services.chat.stream(None, "hello"):
                if b"tool_end" in part:
                    shown.set()

        # As the server does it: the scope cancels again and again until everything in it has ended.
        async with anyio.create_task_group() as connection:
            connection.start_soon(send)
            await asyncio.wait_for(shown.wait(), 5)
            connection.cancel_scope.cancel()
        listed = (await client.get("/api/v1/chat/conversations")).json()["conversations"]
        await asyncio.gather(*client.services.chat._saving)
        path = f"/api/v1/chat/conversations/{listed[0]['id']}"
        messages = (await client.get(path)).json()["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert [part.strip() for part in messages[1]["content"].split("\n\n")] == ["so far", STOPPED]
    assert messages[1]["tool_calls"][0]["name"] == "get_paper_account"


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
