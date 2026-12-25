from __future__ import annotations

from api_support import Connect, ScriptedModel, Step
from test_goals import make, run_now, starting

TOOLS = "/api/v1/assistant/tools"
SETTINGS = "/api/v1/assistant/settings"
MARKET = "get_market_overview"


def declared(model: ScriptedModel) -> set[str]:
    return {tool["function"]["name"] for tool in model.bound}


async def test_a_tool_that_is_off_is_not_offered_and_is_refused(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("", (MARKET, {})), Step("I can't.")])
    async with connect(model) as client:
        listed = {tool["name"]: tool for tool in (await client.get(TOOLS)).json()["tools"]}
        assert listed[MARKET]["on"] is True and listed[MARKET]["effect"] == "read"

        switched = await client.put(f"{TOOLS}/{MARKET}", json={"on": False})
        assert switched.status_code == 200
        # Saving instructions leaves the switches as they are.
        body = {"instructions": "Short.", "max_steps": None, "max_tokens": None}
        assert (await client.put(SETTINGS, json=body)).status_code == 200
        off = {tool["name"] for tool in (await client.get(TOOLS)).json()["tools"] if not tool["on"]}
        assert off == {MARKET}

        for message in ("how is the market?", "/market"):
            events = await client.ask(message)
            (end,) = [data for kind, data in events if kind == "tool_end"]
            assert end["ok"] is False and end["error"].startswith("You switched")
        assert MARKET not in declared(model) and "get_quote" in declared(model)

        await client.put(f"{TOOLS}/{MARKET}", json={"on": True})
        events = await client.ask("/market")
        assert [data["ok"] for kind, data in events if kind == "tool_end"] == [True]


async def test_only_a_tool_that_exists_is_switched(connect: Connect) -> None:
    async with connect() as client:
        assert (await client.put(f"{TOOLS}/no_such_tool", json={"on": False})).status_code == 404


async def test_a_goal_does_not_use_a_tool_that_is_off(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("", (MARKET, {})), Step("Done.")])
    async with starting(connect, model) as client:
        await client.put(f"{TOOLS}/{MARKET}", json={"on": False})
        report = await run_now(client, await make(client))
        assert [call["ok"] for call in report["tool_calls"]] == [False]
        assert MARKET not in declared(model)
