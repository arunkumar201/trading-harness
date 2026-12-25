"""First steps, the status page, downloads of data and closing an account."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from api_support import Client, Connect, client_for
from harness_api.audit import verify
from harness_api.db import (
    AuditRow,
    ConversationRow,
    JobRow,
    MessageRow,
    UserRow,
    WatchlistRow,
)
from harness_research.store import events as research_steps
from sqlalchemy import func, select, update
from test_organisations import two

PASSWORD = "correct horse battery"
OWN = {"Origin": "http://localhost"}
API = "/api/v1"
PUBLIC = {f"research/{name}.json" for name in ("models", "forecasts", "news", "news_impacts")}


async def sign_in(client: Client, name: str | None) -> Client:
    client.headers.update(OWN)
    reply = await client.post(f"{API}/session", json={"name": name, "password": PASSWORD})
    assert reply.status_code == 204, reply.text
    return client


async def person(owner: Client, name: str, role: str) -> Client:
    body = {"name": name, "role": role, "password": PASSWORD, "temporary": False}
    assert (await owner.post(f"{API}/users", json=body)).status_code == 201
    return await sign_in(client_for(owner), name)


def files(reply: httpx.Response) -> dict[str, Any]:
    assert reply.status_code == 200, reply.text
    assert reply.headers["content-disposition"].endswith('.zip"')
    with zipfile.ZipFile(io.BytesIO(reply.content)) as found:
        return {
            name: json.loads(found.read(name)) if name.endswith(".json") else found.read(name)
            for name in found.namelist()
        }


async def ask(client: Client, question: str) -> None:
    reply = await client.post(f"{API}/chat", json={"conversation_id": None, "message": question})
    assert reply.status_code == 200


def done(steps: list[dict[str, Any]]) -> set[str]:
    return {step["key"] for step in steps if step["done"]}


async def test_a_step_is_done_when_the_app_says_so(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client, None)
        asha = await person(owner, "asha", "admin")
        ravi = await person(owner, "ravi", "trader")
        vani = await person(owner, "vani", "viewer")

        guide = (await asha.get(f"{API}/guide")).json()
        assert done(guide["workspace"]) == {"admin", "people"}
        assert done(guide["you"]) == set()

        await ask(ravi, "/market")
        await ravi.post(f"{API}/preferences/watchlist", json={"symbols": ["ZELQORA"], "version": 0})
        ticket = {"symbol": "ZELQORA", "side": "BUY", "quantity": 1, "order_type": "MARKET"}
        await ravi.post(f"{API}/paper/orders", json=ticket | {"client_order_id": "first"})
        guide = (await ravi.get(f"{API}/guide")).json()
        assert guide["workspace"] == []
        assert done(guide["you"]) == {"question", "watchlist", "order"}
        # What one person did is no step of another's.
        assert done((await asha.get(f"{API}/guide")).json()["you"]) == set()
        # A viewer is not sent to what the server would refuse.
        steps = (await vani.get(f"{API}/guide")).json()["you"]
        assert {step["key"] for step in steps} == {"two_step", "watchlist"}


async def test_closing_the_guide_is_for_one_person(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client, None)
        await person(owner, "asha", "admin")
        vani = await person(owner, "vani", "viewer")
        for hidden in (True, True, False):
            reply = await vani.post(f"{API}/guide", json={"hidden": hidden})
            assert reply.json()["hidden"] is hidden
        await vani.post(f"{API}/guide", json={"hidden": True})
        assert (await vani.get(f"{API}/guide")).json()["hidden"] is True
        assert (await owner.get(f"{API}/guide")).json()["hidden"] is False


async def test_your_download_has_your_work_and_no_secret(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client, None)
        await person(owner, "asha", "admin")
        ravi = await person(owner, "ravi", "trader")
        ravina = await person(owner, "ravina", "trader")
        await ask(ravi, "/quote ZELQORA")
        await ask(ravina, "/quote NIMBRASK")
        reply = await ravi.post(f"{API}/account/export", json={})
        found = files(reply)
        assert found["profile.json"]["name"] == "ravi"
        assert [chat["title"] for chat in found["chats.json"]] == ["/quote ZELQORA"]
        assert found["chats.json"][0]["messages"][0]["content"] == "/quote ZELQORA"
        text = json.dumps({name: value for name, value in found.items() if name != "README.txt"})
        assert "argon2" not in text
        assert "ravina" not in text  # a name that starts the same is someone else
        assert "account.export" in {entry["action"] for entry in found["activity.json"]}


async def test_the_installation_without_anyones_private_work(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client, None)
        await person(owner, "asha", "admin")
        ravi = await person(owner, "ravi", "trader")
        await ask(ravi, "a very private question")
        assert (await ravi.post(f"{API}/admin/export", json={})).status_code == 403
        found = files(await owner.post(f"{API}/admin/export", json={}))
        text = json.dumps({name: value for name, value in found.items() if name != "README.txt"})
        assert "argon2" not in text and "very private" not in text
        assert found["private.json"] == [{"person": "ravi", "chats": 1}]
        assert {user["name"] for user in found["users.json"]} == {"asha", "ravi"}
        # The copy and its newest hash fit, and making it is on record itself.
        log, head = found["activity_log.json"], found["activity_head.json"]
        assert (log[-1]["seq"], log[-1]["hash"]) == (head["number"], head["hash"])
        assert log[-1]["action"] == "data.export"


async def test_a_download_holds_one_organisation(connect: Connect) -> None:
    """Both have an admin called asha, so nothing here is told apart by its name."""
    async with two(connect, live_sample_ticks_per_second=1) as (first, other):
        stocks = ("ZELQORA", "NIMBRASK")
        for client, stock, layout in zip(
            (first, other), stocks, ("Desk one", "Desk two"), strict=True
        ):
            await ask(client, f"/quote {stock}")
            ticket = {"symbol": stock, "side": "BUY", "quantity": 1, "order_type": "MARKET"}
            body = ticket | {"client_order_id": f"of-{stock}"}
            assert (await client.post(f"{API}/paper/orders", json=body)).is_success
            alert = {
                "name": layout,
                "instrument_id": f"NSE:{stock}",
                "trigger": {"kind": "price_level", "side": "above", "level": "0.05"},
            }
            made = await client.post(f"{API}/tools/create_alert", json={"arguments": alert})
            assert made.is_success, made.text
            run = {"symbol": stock, "question": f"About {stock}"}
            made = await client.post(f"{API}/tools/start_research", json={"arguments": run})
            assert made.is_success, made.text

        for client, mine, others in ((first, *stocks), (other, *reversed(stocks))):
            own = files(await client.post(f"{API}/account/export", json={}))
            assert [chat["title"] for chat in own["chats.json"]] == [f"/quote {mine}"]
            assert [run["symbol"] for run in own["research.json"]] == [mine]
            shared = files(await client.post(f"{API}/admin/export", json={}))
            assert shared["alerts.json"][0]["instrument_id"] == f"NSE:{mine}"
            assert shared["private.json"] == [{"person": "asha", "chats": 1, "research": 1}]
            log, head = shared["activity_log.json"], shared["activity_head.json"]
            assert (log[-1]["seq"], log[-1]["hash"]) == (head["number"], head["hash"])
            assert len({row["organisation_id"] for row in log}) == 1
            # What is public names every stock, so only what belongs to a customer is searched.
            for name, rows in (own | shared).items():
                if name not in PUBLIC:
                    assert others not in json.dumps(rows, default=str), name


async def test_the_guide_of_a_later_organisation_asks_for_no_server_setting(
    connect: Connect,
) -> None:
    async with two(connect) as (first, other):
        steps = [
            {step["key"] for step in (await one.get(f"{API}/guide")).json()["workspace"]}
            for one in (first, other)
        ]
        # Nor for an account in place of the owner's password, which opens only the first one.
        assert steps[0] - steps[1] == {"admin", "prices", "model"}


async def test_closing_an_account(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client, None)
        asha = await person(owner, "asha", "admin")
        ravi = await person(owner, "ravi", "trader")
        await ask(ravi, "/market")
        await ask(asha, "/market")
        ticket = {"symbol": "ZELQORA", "side": "BUY", "quantity": 1, "order_type": "MARKET"}
        await ravi.post(f"{API}/paper/orders", json=ticket | {"client_order_id": "first"})
        await ravi.post(f"{API}/preferences/watchlist", json={"symbols": ["ZELQORA"], "version": 0})
        sessions = client.services.sessions
        async with sessions() as session:
            before = await session.scalar(select(func.count()).select_from(AuditRow))

        close = f"{API}/account/close"
        assert (await ravi.post(close, json={"name": "asha"})).status_code == 422
        assert (await ravi.post(close, json={"name": "Ravi"})).status_code == 204
        assert (await ravi.get(f"{API}/account")).status_code == 401

        async with sessions() as session:
            assert await session.scalar(select(UserRow.id).where(UserRow.name == "ravi")) is None
            assert await session.scalar(select(func.count()).select_from(ConversationRow)) == 1
            assert await session.scalar(select(func.count()).select_from(MessageRow)) == 2
            assert await session.scalar(select(func.count()).select_from(WatchlistRow)) == 0
            after = await session.scalar(select(func.count()).select_from(AuditRow))
        assert after == (before or 0) + 1
        assert (await verify(sessions)).ok
        # The account is shared, so its orders stay.
        assert len((await owner.get(f"{API}/paper/orders")).json()["orders"]) == 1


async def test_who_cannot_close(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client, None)
        asha = await person(owner, "asha", "admin")
        await ask(asha, "/market")
        close = f"{API}/account/close"
        assert (await owner.post(close, json={"name": "owner"})).status_code == 409
        last = await asha.post(close, json={"name": "asha"})
        assert last.status_code == 409 and "last admin" in last.text
        async with client.services.sessions() as session:  # and nothing was deleted on the way
            assert await session.scalar(select(func.count()).select_from(ConversationRow)) == 1


async def test_a_run_at_work_holds_the_account_open(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client, None)
        await person(owner, "asha", "admin")
        ravi = await person(owner, "ravi", "trader")
        run = await ravi.post(f"{API}/research/backtests", json={"strategy": "momentum"})
        assert run.status_code == 202, run.text
        refused = await ravi.post(f"{API}/account/close", json={"name": "ravi"})
        assert refused.status_code == 409 and "still at work" in refused.text
        await ravi.post(f"{API}/research/backtests/{run.json()['id']}/cancel")
        assert (await ravi.post(f"{API}/account/close", json={"name": "ravi"})).status_code == 204
        async with client.services.sessions() as session:
            assert await session.scalar(select(func.count()).select_from(JobRow)) == 0


async def test_factor_tests_and_research_steps_are_private_too(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client, None)
        await person(owner, "asha", "admin")
        ravi = await person(owner, "ravi", "trader")
        switch = {"revision": 0, "enabled": True}
        turned = await owner.patch(f"{API}/integrations/vibe_factors", json=switch)
        assert turned.status_code == 200, turned.text
        factor = (await ravi.get(f"{API}/factors")).json()["factors"][0]["id"]
        run = (await ravi.post(f"{API}/factor-runs", json={"factor": factor})).json()["id"]
        mine = files(await ravi.post(f"{API}/account/export", json={}))
        assert [test["asked"]["factor"] for test in mine["factor_tests.json"]] == [factor]
        assert files(await owner.post(f"{API}/account/export", json={}))["factor_tests.json"] == []

        body = {"arguments": {"symbol": "ZELQORA"}}
        asked = (await ravi.post(f"{API}/tools/start_research", json=body)).json()["data"]
        await ravi.get(f"{API}/research/runs/{asked['run_id']}/events")  # until it is done
        close = f"{API}/account/close"
        refused = await ravi.post(close, json={"name": "ravi"})
        assert refused.status_code == 409 and "still at work" in refused.text
        await ravi.post(f"{API}/factor-runs/{run}/cancel")
        async with client.services.sessions() as session:
            assert await session.scalar(select(func.count()).select_from(research_steps))
        assert (await ravi.post(close, json={"name": "ravi"})).status_code == 204
        async with client.services.sessions() as session:
            assert await session.scalar(select(func.count()).select_from(JobRow)) == 0
            assert await session.scalar(select(func.count()).select_from(research_steps)) == 0


async def test_the_status_page(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client, None)
        await person(owner, "asha", "admin")
        ravi = await person(owner, "ravi", "trader")
        status = (await ravi.get(f"{API}/status")).json()
        parts = {part["key"]: part for part in status["parts"]}
        assert len(parts) == len(status["parts"])
        assert parts["database"]["state"] == parts["work"]["state"] == "ok"
        data = {item["key"]: item["state"] for item in status["data"]}
        assert data["daily"] == "sample" and data["news"] == "none"

        # Nobody works in this test, so a run that waits long enough shows.
        await ravi.post(f"{API}/research/backtests", json={"strategy": "momentum"})
        async with client.services.sessions.begin() as session:
            long_ago = datetime.now(UTC) - timedelta(hours=1)
            await session.execute(update(JobRow).values(run_after=long_ago))
        await ravi.post(f"{API}/paper/kill-switch", json={"engaged": True, "reason": "a test"})
        status = (await ravi.get(f"{API}/status")).json()
        parts = {part["key"]: part for part in status["parts"]}
        assert "1 job has waited" in parts["work"]["detail"]
        assert parts["paper"]["state"] == "limited"
        assert status["overall"] == "limited"
