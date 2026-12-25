"""Chats, backtests, order drafts and research runs show only to the person who made them."""

# ruff: noqa: S608 - only our own constants go into the SQL here
from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from api_support import (
    Client,
    Connect,
    ScriptedModel,
    Step,
    backtest_in,
    backtest_worker,
    client_for,
)
from harness_api.context import OWNER, Caller, Role
from harness_api.db import (
    BacktestRow,
    ConversationRow,
    OrderDraftRow,
    create_engine,
    create_sessions,
    downgrade,
    migrate,
)
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

PASSWORD = "correct horse battery"
OWN = {"Origin": "http://localhost"}
TOKEN = "script-token"
ORDER = {"symbol": "ZELQORA", "side": "BUY", "quantity": 1}
CHATS = "/api/v1/chat/conversations"
BACKTESTS = "/api/v1/research/backtests"
DRAFTS = "/api/v1/paper/drafts"
# With the owner and a script, everyone who can call. The first user has to be an admin.
PEOPLE = {"boss": "admin", "asha": "trader", "ravi": "trader", "guest": "viewer"}
MAKERS = ("owner", "asha", "ravi", "boss", "script")


async def sign_in(client: Client, name: str | None) -> Client:
    body = {"password": PASSWORD} | ({"name": name} if name else {})
    reply = await client.post("/api/v1/session", json=body, headers=OWN)
    assert reply.status_code == 204, reply.text
    client.headers.update(OWN)
    return client


async def add_user(owner: Client, name: str, role: str) -> Client:
    person = {"name": name, "role": role, "password": PASSWORD, "temporary": False}
    assert (await owner.post("/api/v1/users", json=person)).status_code == 201
    return await sign_in(client_for(owner), name)


@asynccontextmanager
async def everyone(connect: Connect, **options: Any) -> AsyncIterator[dict[str, Client]]:
    options = {
        "harness_password": PASSWORD,
        "harness_api_token": TOKEN,
        "research_in_api": False,
        "chat_per_minute": 100,
        "backtests_per_minute": 100,
        **options,
    }
    async with connect(**options) as client:
        script = client_for(client)
        script.headers["Authorization"] = f"Bearer {TOKEN}"
        owner = await sign_in(client, None)
        yield {
            "owner": owner,
            "script": script,
            **{name: await add_user(owner, name, role) for name, role in PEOPLE.items()},
        }


async def tool(client: Client, name: str, **arguments: Any) -> Any:
    return await client.post(f"/api/v1/tools/{name}", json={"arguments": arguments})


async def ids(client: Client, path: str, key: str) -> set[str]:
    return {row["id"] for row in (await client.get(path)).json()[key]}


async def test_a_chat_shows_only_to_whoever_wrote_it(connect: Connect) -> None:
    async with everyone(connect) as who:
        made = {name: (await who[name].ask("/help"))[0][1]["id"] for name in MAKERS}
        for name, client in who.items():
            mine = {made[name]} if name in made else set()
            assert await ids(client, CHATS, "conversations") == mine, name
            missing = await client.get(f"{CHATS}/nope")
            assert missing.status_code == 404
            for chat in made.values():
                reply = await client.get(f"{CHATS}/{chat}")
                if chat in mine:
                    assert reply.json()["messages"][0]["content"] == "/help"
                else:
                    assert (reply.status_code, reply.json()) == (404, missing.json()), name

        for name in MAKERS:
            for chat in made.values():
                body = {"conversation_id": chat, "message": "/help"}
                reply = await who[name].post("/api/v1/chat", json=body)
                assert reply.status_code == (200 if chat == made[name] else 404), name
        for name in MAKERS:  # nobody else's message got in
            shown = (await who[name].get(f"{CHATS}/{made[name]}")).json()
            assert [m["role"] for m in shown["messages"]] == ["user", "assistant"] * 2


async def test_the_agent_never_reads_another_persons_chat(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("Noted."), Step("Hello.")])
    async with everyone(connect, model=model) as who:
        first = (await who["asha"].ask("My secret plan"))[0][1]["id"]
        body = {"conversation_id": first, "message": "What did I say?"}
        assert (await who["ravi"].post("/api/v1/chat", json=body)).status_code == 404
        await who["ravi"].ask("What did I say?")
    assert "secret plan" in str(model.seen[0]) and "secret plan" not in str(model.seen[1])


async def test_a_backtest_shows_only_to_whoever_ran_it(connect: Connect) -> None:
    async with everyone(connect) as who:
        made: dict[str, set[str]] = {
            name: {(await who[name].post(BACKTESTS, json={})).json()["id"]}
            for name in ("owner", "asha")
        }
        assert made["owner"] != made["asha"]  # the same settings, and still a run each
        for name, client in who.items():
            assert await ids(client, BACKTESTS, "jobs") == made.get(name, set()), name
            (asked,) = made["asha"]
            if name in ("owner", "ravi", "boss", "script"):
                refused = await client.post(f"{BACKTESTS}/{asked}/cancel")
                assert refused.status_code == 404, name
                reply = await tool(client, "get_backtest", run_id=asked)
                assert reply.status_code == 400, name
        async with backtest_worker(who["owner"]):
            for name in ("owner", "asha"):
                (run,) = made[name]
                await backtest_in(who[name], run, "done")
        made["script"] = {(await tool(who["script"], "run_backtest")).json()["data"]["run_id"]}
        events = await who["ravi"].ask("/backtest momentum")
        (end,) = [event for kind, event in events if kind == "tool_end"]
        made["ravi"] = {end["result"]["data"]["run_id"]}
        for name, client in who.items():
            assert await ids(client, BACKTESTS, "runs") == made.get(name, set()), name
            missing = await client.get(f"{BACKTESTS}/nope")
            for run in set().union(*made.values()):
                reply = await client.get(f"{BACKTESTS}/{run}")
                if run in made.get(name, set()):
                    assert reply.json()["id"] == run
                else:
                    assert (reply.status_code, reply.json()) == (404, missing.json()), name


async def test_a_draft_answers_only_whoever_asked_for_it(connect: Connect) -> None:
    async with everyone(connect) as who:
        made = (await tool(who["asha"], "draft_paper_order", **ORDER)).json()["data"]["draft"]
        made, seen = made["id"], {"draft_hash": made["draft_hash"]}
        for name in (*MAKERS, "guest"):
            listed = (await who[name].get(DRAFTS)).json()["drafts"]
            assert [d["id"] for d in listed] == ([made] if name == "asha" else []), name
        for name in ("ravi", "boss", "owner", "script"):
            for method, end in (("POST", "/confirm"), ("DELETE", "")):
                missing = await who[name].request(method, f"{DRAFTS}/nope{end}", json=seen)
                reply = await who[name].request(method, f"{DRAFTS}/{made}{end}", json=seen)
                # Only a person can confirm: a script is refused before anyone looks for it.
                expected = 403 if (name, method) == ("script", "POST") else 404
                assert (reply.status_code, reply.json()) == (expected, missing.json()), name
        assert (await who["owner"].get("/api/v1/paper/account")).json()["orders"] == []

        placed = await who["asha"].post(f"{DRAFTS}/{made}/confirm", json=seen)
        assert placed.json()["status"] == "OPEN"
        # Once it is an order it is on the account that everybody shares, but the draft isn't.
        assert (await who["ravi"].post(f"{DRAFTS}/{made}/confirm", json=seen)).status_code == 404
        orders = (await who["ravi"].get("/api/v1/paper/orders")).json()["orders"]
        assert [order["id"] for order in orders] == [placed.json()["id"]]


async def test_a_research_run_shows_only_to_whoever_started_it(connect: Connect) -> None:
    async with everyone(connect) as who:
        ask = {"symbol": "ZELQORA", "question": "Why did it fall?"}
        # The same question from two people is two runs, or the second would get the first one's.
        made = {
            name: (await tool(who[name], "start_research", **ask)).json()["data"]["run_id"]
            for name in ("asha", "ravi")
        }
        assert made["asha"] != made["ravi"]
        again = await tool(who["asha"], "start_research", **ask)
        assert again.json()["data"]["run_id"] == made["asha"]

        for name, client in who.items():
            listed = (await tool(client, "list_research_runs")).json()["data"]["runs"]
            assert [r["run_id"] for r in listed] == ([made[name]] if name in made else []), name
            missing = await tool(client, "get_research_report", run_id="nope")
            for run in made.values():
                reply = await tool(client, "get_research_report", run_id=run)
                if made.get(name) == run:
                    assert reply.json()["data"]["status"] == "queued"
                else:
                    assert reply.status_code == missing.status_code == 400
                    assert reply.text == missing.text.replace("nope", run), name
        assert (await tool(who["boss"], "cancel_research", run_id=made["asha"])).status_code == 400
        report = await tool(who["asha"], "get_research_report", run_id=made["asha"])
        assert report.json()["data"]["status"] == "queued"
        (end,) = [e for k, e in await who["ravi"].ask(f"/report {made['asha']}") if k == "tool_end"]
        assert end["ok"] is False and "no research run" in end["error"]


async def test_a_new_user_with_an_old_name_starts_empty(connect: Connect) -> None:
    async with everyone(connect) as who:
        chat = (await who["asha"].ask("/help"))[0][1]["id"]
        assert (await who["owner"].delete("/api/v1/users/asha")).status_code == 204
        other = await add_user(who["owner"], "asha", "admin")
        assert await ids(other, CHATS, "conversations") == set()
        assert (await other.get(f"{CHATS}/{chat}")).status_code == 404


async def test_this_machine_and_the_owner_are_the_same_person(connect: Connect) -> None:
    """Setting a password later must not hide what was made before."""
    async with connect() as client:
        chat = (await client.ask("/help"))[0][1]["id"]
    async with connect(harness_password=PASSWORD) as client:
        assert await ids(await sign_in(client, None), CHATS, "conversations") == {chat}


def test_only_the_owner_gets_what_has_no_owner() -> None:
    assert Caller("session", role=Role.ADMIN).owner == OWNER
    assert Caller("local", role=Role.ADMIN).owner == OWNER
    others = [
        Caller(),
        Caller("anonymous"),
        Caller("token", role=Role.TRADER),
        # This machine while the database hasn't said yet whether there are users.
        Caller("local", role=Role.VIEWER),
        Caller("session", role=Role.ADMIN, user="asha", user_id="1f"),
    ]
    assert len({who.owner for who in others} | {OWNER}) == len(others) + 1
    assert all(who.owner for who in others)


async def test_the_audit_log_names_who_signed_in(connect: Connect) -> None:
    async with everyone(connect) as who:
        wrong = {"name": "ravi", "password": "not the password"}
        stranger = client_for(who["owner"])
        assert (await stranger.post("/api/v1/session", json=wrong)).status_code == 401
        nobody = {"name": "nobody", "password": "not the password"}
        await stranger.post("/api/v1/session", json=nobody)
        await who["asha"].delete("/api/v1/session")
        entries = (await who["guest"].get("/api/v1/audit")).json()["entries"]
        seen = [(e["action"], e["actor"]) for e in entries if e["action"].startswith("session.")]
        out, unknown, refused, *logins = seen
        assert unknown == ("session.refused", "anonymous")
        assert refused == ("session.refused", "anonymous:ravi")
        assert [actor.rpartition(":")[0] for _, actor in reversed(logins)] == [
            "session",  # the owner has no name
            *(f"session:{name}" for name in PEOPLE),
        ]
        signed_in = next(actor for _, actor in logins if actor.startswith("session:asha:"))
        assert out == ("session.logout", signed_in)


# --- the migration ----------------------------------------------------------------------------

WHEN = "2026-12-22 09:00:00+00:00"
RUN = (
    "INSERT INTO research_runs (id, symbol, question, status, state, attempts, cancel_requested, "
    "created_at, updated_at{columns}) VALUES ('{id}', 'ZELQORA', 'Why?', 'queued', '{{}}', 0, "
    f"false, '{WHEN}', '{WHEN}'{{values}})"
)


async def test_old_rows_become_the_owners_and_go_down_again(
    connect: Connect, database_url: str
) -> None:
    engine = create_engine(database_url)
    await migrate(engine, "0010")
    empty = json.dumps({})
    async with engine.begin() as connection:
        for statement in (
            f"INSERT INTO conversations VALUES ('chat', 'Old', '{WHEN}', '{WHEN}')",
            f"INSERT INTO backtest_runs VALUES ('test', '{WHEN}', 'momentum', true, '{empty}', "
            f"'{empty}')",
            "INSERT INTO order_drafts (id, account_id, ticket, estimated_value, estimated_charges, "
            f"status, created_at, expires_at) VALUES ('draft', 'default', '{empty}', 1, 1, 'OPEN', "
            f"'{WHEN}', '{WHEN}')",
            RUN.format(id="run", columns="", values=""),
        ):
            await connection.exec_driver_sql(statement)
    await migrate(engine)

    async with everyone(connect) as who:
        for name, client in who.items():
            mine = name == "owner"
            assert await ids(client, CHATS, "conversations") == ({"chat"} if mine else set())
            assert await ids(client, BACKTESTS, "runs") == ({"test"} if mine else set())
            assert (await client.get(f"{CHATS}/chat")).status_code == (200 if mine else 404)
            runs = (await tool(client, "list_research_runs")).json()["data"]["runs"]
            assert [run["run_id"] for run in runs] == (["run"] if mine else [])
    async with create_sessions(engine)() as session:
        assert await session.scalar(select(OrderDraftRow.owner_id)) == OWNER

    async with engine.begin() as connection:  # someone else asks the same at the same time
        second = RUN.format(id="run2", columns=", requested_by", values=", 'asha'")
        await connection.exec_driver_sql(second)
    with pytest.raises(IntegrityError):
        async with engine.begin() as connection:
            await connection.exec_driver_sql(second.replace("run2", "run3"))

    await downgrade(engine, "0010")
    async with engine.connect() as connection:
        left = await connection.execute(text("SELECT id, status FROM research_runs ORDER BY id"))
        assert [tuple(row) for row in left] == [("run", "queued"), ("run2", "cancelled")]
        assert await connection.scalar(text("SELECT count(*) FROM conversations")) == 1
    await migrate(engine)
    async with create_sessions(engine)() as session:
        assert await session.scalar(select(ConversationRow.owner_id)) == OWNER
        assert await session.scalar(select(BacktestRow.owner_id)) == OWNER
    await engine.dispose()


async def test_a_row_written_by_the_older_version_is_the_owners(database_url: str) -> None:
    """While an upgrade rolls out, it still inserts without the new column."""
    engine = create_engine(database_url)
    await migrate(engine)
    now = datetime.now(UTC)
    async with create_sessions(engine).begin() as session:
        session.add(ConversationRow(id="new", title="x", created_at=now, updated_at=now))
    async with create_sessions(engine)() as session:
        assert await session.scalar(select(ConversationRow.owner_id)) == OWNER
    await engine.dispose()
