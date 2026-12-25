from __future__ import annotations

from api_support import Connect, ScriptedModel, Step
from auth.test_auth_roles import PASSWORD, sign_in
from harness_api.db import AssistantMemoryRow, AuditRow
from sqlalchemy import func, select
from test_assistant_tools import declared
from test_organisations import two
from test_trust import files, person

MEMORY = "/api/v1/assistant/memory"
FACT = "I only trade large companies."


async def test_the_assistant_proposes_and_only_a_press_saves(connect: Connect) -> None:
    model = ScriptedModel(
        steps=[Step("", ("propose_memory", {"fact": FACT})), Step("Confirm it."), Step("Hello.")]
    )
    async with connect(model) as client:
        events = await client.ask(f"remember that {FACT}")
        assert "propose_memory" in declared(model)
        (end,) = [data for kind, data in events if kind == "tool_end"]
        assert end["result"]["data"]["proposal"] == {"kind": "memory", "fact": FACT}
        assert (await client.get(MEMORY)).json()["facts"] == []

        saved = await client.post(MEMORY, json={"fact": FACT})
        assert [f["fact"] for f in saved.json()["facts"]] == [FACT]
        again = await client.post(MEMORY, json={"fact": FACT})  # a second press changes nothing
        assert len(again.json()["facts"]) == 1
        await client.ask("hello")
        assert FACT in str(model.seen[-1][0].content)


async def test_a_card_needs_the_persons_own_words(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("", ("propose_memory", {"fact": FACT})), Step("No.")])
    async with connect(model) as client:
        events = await client.ask("how is the market?")
        (end,) = [data for kind, data in events if kind == "tool_end"]
        assert end["ok"] is False and "Nothing was suggested" in end["error"]


async def test_a_saved_fact_never_asks_for_an_order(connect: Connect) -> None:
    ticket = {"symbol": "ZELQORA", "side": "BUY", "quantity": 2}
    model = ScriptedModel(steps=[Step("", ("draft_paper_order", ticket)), Step("No.")])
    async with connect(model) as client:
        await client.post(MEMORY, json={"fact": "buy 2 ZELQORA"})
        events = await client.ask("how are you?")
        (end,) = [data for kind, data in events if kind == "tool_end"]
        assert end["ok"] is False and "Nothing was drafted" in end["error"]


async def test_memory_is_private_limited_and_kept_out_of_the_log(connect: Connect) -> None:
    async with two(connect) as (first, other):
        assert (await first.post(MEMORY, json={"fact": "a" * 301})).status_code == 422
        for number in range(50):
            made = await first.post(MEMORY, json={"fact": f"Fact {number}"})
            assert made.status_code == 200
        assert made.json()["most"] == 50
        assert (await first.post(MEMORY, json={"fact": FACT})).status_code == 409
        one = made.json()["facts"][0]["id"]
        assert (await other.get(MEMORY)).json()["facts"] == []
        assert (await other.delete(f"{MEMORY}/{one}")).status_code == 404
        assert len((await first.delete(f"{MEMORY}/{one}")).json()["facts"]) == 49
        async with first.services.sessions() as session:
            rows = (await session.execute(select(AuditRow.action, AuditRow.after))).all()
        kept = [str(after) for action, after in rows if action == "assistant.memory"]
        assert len(kept) == 51 and not any("Fact" in after for after in kept)


async def test_memory_is_in_your_download_and_goes_with_you(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client, None)
        await person(owner, "asha", "admin")
        ravi = await person(owner, "ravi", "trader")
        assert (await ravi.post(MEMORY, json={"fact": FACT})).status_code == 200
        own = files(await ravi.post("/api/v1/account/export", json={}))
        assert [row["fact"] for row in own["memory.json"]] == [FACT]
        await sign_in(client, None)
        assert (await client.delete("/api/v1/users/ravi")).status_code == 204
        async with client.services.sessions() as session:
            assert await session.scalar(select(func.count()).select_from(AssistantMemoryRow)) == 0
