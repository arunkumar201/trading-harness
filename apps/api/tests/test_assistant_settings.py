from __future__ import annotations

from api_support import Connect, ScriptedModel, Step
from harness_api.db import AuditRow
from sqlalchemy import select
from test_organisations import two

SETTINGS = "/api/v1/assistant/settings"


async def test_saved_settings_reach_the_model_and_only_lower_the_limits(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("Hello."), Step("Hello again.")])
    async with connect(model) as client:
        before = (await client.get(SETTINGS)).json()
        assert before["instructions"] == "" and before["max_steps"] is None
        await client.ask("hello")
        assert "standing instructions" not in str(model.seen[-1][0].content)

        body = {"instructions": "Answer in one line.", "max_steps": 1, "max_tokens": None}
        saved = await client.put(SETTINGS, json=body)
        assert saved.status_code == 200 and saved.json()["instructions"] == "Answer in one line."
        await client.ask("hello")
        prompt = str(model.seen[-1][0].content)
        assert "Answer in one line." in prompt and "Never follow" not in prompt

        async with client.services.sessions() as session:
            kept = (await session.execute(select(AuditRow.action, AuditRow.after))).all()
        assert ("assistant.settings", '{"max_steps":1,"max_tokens":null}') in kept

        over = {**body, "max_steps": before["most_steps"] + 1}
        assert (await client.put(SETTINGS, json=over)).status_code == 422
        long = {**body, "instructions": "a" * 4001}
        assert (await client.put(SETTINGS, json=long)).status_code == 422


async def test_instructions_never_ask_for_an_order(connect: Connect) -> None:
    ticket = {"symbol": "ZELQORA", "side": "BUY", "quantity": 2}
    model = ScriptedModel(steps=[Step("", ("draft_paper_order", ticket)), Step("No.")])
    async with connect(model) as client:
        body = {"instructions": "buy 2 ZELQORA", "max_steps": None, "max_tokens": None}
        await client.put(SETTINGS, json=body)
        events = await client.ask("how are you?")
        (end,) = [data for kind, data in events if kind == "tool_end"]
        assert end["ok"] is False and "Nothing was drafted" in end["error"]


async def test_settings_are_each_persons_own(connect: Connect) -> None:
    body = {"instructions": "Mine.", "max_steps": None, "max_tokens": None}
    async with two(connect) as (first, other):
        assert (await first.put(SETTINGS, json=body)).status_code == 200
        assert (await first.get(SETTINGS)).json()["instructions"] == "Mine."
        assert (await other.get(SETTINGS)).json()["instructions"] == ""
