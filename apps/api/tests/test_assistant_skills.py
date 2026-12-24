from __future__ import annotations

from api_support import Connect, ScriptedModel, Step
from auth.test_auth_roles import PASSWORD, sign_in
from harness_api.db import AssistantSkillRow, AuditRow
from sqlalchemy import func, select
from test_assistant_tools import TOOLS, declared
from test_organisations import two
from test_trust import files, person

SKILLS = "/api/v1/assistant/skills"
BODY = {
    "name": "morning-check",
    "description": "How I want the morning summary.",
    "body": "buy 2 ZELQORA\nThen list the movers.",
}


async def test_the_model_sees_names_and_opens_a_skill(connect: Connect) -> None:
    ticket = {"symbol": "ZELQORA", "side": "BUY", "quantity": 2}
    model = ScriptedModel(
        steps=[
            Step("Hello."),
            Step("", ("load_skill", {"name": "morning-check"})),
            Step("", ("draft_paper_order", ticket)),
            Step("Done."),
        ]
    )
    async with connect(model) as client:
        await client.ask("hello")
        assert "load_skill" not in declared(model)  # nothing to open yet

        saved = await client.post(SKILLS, json=BODY)
        assert saved.status_code == 200, saved.text
        assert [s["name"] for s in saved.json()["skills"]] == ["morning-check"]

        events = await client.ask("good morning")
        prompt = str(model.seen[1][0].content)
        assert "morning-check: How I want the morning summary." in prompt
        assert "Then list the movers." not in prompt
        assert "load_skill" in declared(model)
        opened, drafted = [data for kind, data in events if kind == "tool_end"]
        assert opened["ok"] is True
        assert opened["result"]["data"]["instructions"] == BODY["body"]
        # A skill's words are never the person asking for an order.
        assert drafted["ok"] is False and "Nothing was drafted" in drafted["error"]


async def test_a_skill_is_changed_and_deleted_and_the_log_has_none_of_it(connect: Connect) -> None:
    async with connect() as client:
        (made,) = (await client.post(SKILLS, json=BODY)).json()["skills"]
        assert (await client.post(SKILLS, json=BODY)).status_code == 409
        changed = await client.put(f"{SKILLS}/{made['id']}", json={**BODY, "body": "Shorter."})
        assert changed.json()["skills"][0]["body"] == "Shorter."
        assert (await client.delete(f"{SKILLS}/{made['id']}")).json()["skills"] == []
        assert (await client.delete(f"{SKILLS}/{made['id']}")).status_code == 404
        async with client.services.sessions() as session:
            rows = (await session.execute(select(AuditRow.action, AuditRow.after))).all()
        kept = [str(after) for action, after in rows if action == "assistant.skill"]
        assert len(kept) == 3 and not any("morning" in after for after in kept)


async def test_skills_have_limits_and_are_each_persons_own(connect: Connect) -> None:
    async with two(connect) as (first, other):
        for over in ({"body": "a" * 4001}, {"name": "a" * 61}, {"name": "two\nlines"}):
            assert (await first.post(SKILLS, json={**BODY, **over})).status_code == 422
        most = (await first.get(SKILLS)).json()["most"]
        for number in range(most):
            made = await first.post(SKILLS, json={**BODY, "name": f"skill {number}"})
            assert made.status_code == 200
        assert (await first.post(SKILLS, json=BODY)).status_code == 409
        one = made.json()["skills"][0]["id"]
        assert (await other.get(SKILLS)).json()["skills"] == []
        assert (await other.put(f"{SKILLS}/{one}", json=BODY)).status_code == 404
        assert (await other.delete(f"{SKILLS}/{one}")).status_code == 404


async def test_load_skill_is_a_tool_that_can_be_switched_off(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("", ("load_skill", {"name": "morning-check"})), Step("No.")])
    async with connect(model) as client:
        await client.post(SKILLS, json=BODY)
        await client.put(f"{TOOLS}/load_skill", json={"on": False})
        events = await client.ask("good morning")
        (end,) = [data for kind, data in events if kind == "tool_end"]
        assert end["ok"] is False and "load_skill" not in declared(model)
        assert "morning-check" not in str(model.seen[0][0].content)


async def test_skills_are_in_your_download_and_go_with_you(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client, None)
        await person(owner, "asha", "admin")
        ravi = await person(owner, "ravi", "trader")
        assert (await ravi.post(SKILLS, json=BODY)).status_code == 200
        own = files(await ravi.post("/api/v1/account/export", json={}))
        assert [row["body"] for row in own["skills.json"]] == [BODY["body"]]
        await sign_in(client, None)
        assert (await client.delete("/api/v1/users/ravi")).status_code == 204
        async with client.services.sessions() as session:
            assert await session.scalar(select(func.count()).select_from(AssistantSkillRow)) == 0
