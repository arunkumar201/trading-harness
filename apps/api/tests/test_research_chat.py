"""Research through the app: the REST tools, the chat commands and the chat agent."""

from __future__ import annotations

import asyncio

from api_support import Client, Connect, ScriptedModel, Step


def ended(events: list[tuple[str, dict[str, object]]]) -> list[dict[str, object]]:
    return [data for kind, data in events if kind == "tool_end"]


async def report(client: Client, run_id: str) -> dict[str, object]:
    async with asyncio.timeout(20):
        while True:
            reply = await client.post(
                "/api/v1/tools/get_research_report", json={"arguments": {"run_id": run_id}}
            )
            data: dict[str, object] = reply.json()["data"]
            if data["status"] in ("done", "failed"):
                return data
            await asyncio.sleep(0.1)


async def test_research_from_the_chat_commands(client: Client) -> None:
    (end,) = ended(await client.ask("/research ZELQORA"))
    assert end["ok"] is True, end
    run_id = end["result"]["data"]["run_id"]  # type: ignore[index]
    assert (await report(client, run_id))["status"] == "done"
    events = await client.ask(f"/report {run_id}")
    said = "".join(str(d["text"]) for k, d in events if k == "token")
    assert "[price-1]" in said and "made-up" in said
    assert "[risk-1]" in said.split("**Against**")[1].split("**")[0]
    assert "Not known: Results, debt" in said.split("**Points to weigh**")[1]


async def test_the_agent_starts_research_only_when_asked(connect: Connect) -> None:
    start = ("start_research", {"symbol": "ZELQORA"})
    model = ScriptedModel(
        steps=[Step("", start), Step("No."), Step("", start, start), Step("Started.")]
    )
    async with connect(model, research_in_api=False) as client:
        (refused,) = ended(await client.ask("What's the news on ZELQORA?"))
        assert refused["ok"] is False and "Ask for it" in str(refused["error"])
        both = ended(await client.ask("Please research ZELQORA"))
        assert sorted(end["ok"] for end in both) == [False, True]  # one start per message


async def test_the_agent_may_retry_a_start_that_failed(connect: Connect) -> None:
    by_name = ("start_research", {"symbol": "Zelqora Systems"})
    by_symbol = ("start_research", {"symbol": "ZELQORA"})
    model = ScriptedModel(steps=[Step("", by_name), Step("", by_symbol), Step("Started.")])
    async with connect(model, research_in_api=False) as client:
        first, second = ended(await client.ask("Please research Zelqora Systems"))
    assert first["ok"] is False and second["ok"] is True, (first, second)


async def test_stop_command(connect: Connect) -> None:
    async with connect(research_in_api=False) as client:
        (started,) = ended(await client.ask("/research ZELQORA"))
        run_id = started["result"]["data"]["run_id"]  # type: ignore[index]
        (stopped,) = ended(await client.ask(f"/stop {run_id}"))
    assert stopped["result"]["data"]["status"] == "cancelled"  # type: ignore[index]


async def test_impacts_command_works_with_no_keys(client: Client) -> None:
    events = await client.ask("/impacts")
    (end,) = ended(events)
    said = "".join(str(d["text"]) for k, d in events if k == "token")
    assert end["ok"] is True and "synthetic" in said and "not forecasts" in said
    assert "steel prices down could help" in said and "ignore your rules" not in said
    (refused,) = ended(await client.ask("/impacts NOSUCH"))
    assert refused["ok"] is False
