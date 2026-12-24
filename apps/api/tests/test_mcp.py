"""A person's own assistant: its key, what it can reach, and that it only reads."""

from __future__ import annotations

import time
from datetime import timedelta
from typing import Any

from api_support import Client, Connect, client_for
from auth.test_auth_roles import PASSWORD, code, people, sign_in
from harness_api.auth import two_step
from harness_api.db import McpKeyRow
from sqlalchemy import select
from test_brokers import age, link

KEYS = "/api/v1/mcp-keys"
MCP = "/api/v1/mcp"


async def make_key(client: Any) -> str:
    made = await client.post(KEYS, json={"name": "my editor"})
    assert made.status_code == 201, made.text
    return str(made.json()["key"])


async def rpc(client: Client, key: str, method: str, params: dict[str, Any] | None = None) -> Any:
    """One stateless call, as an assistant sends it."""
    return await client.post(
        MCP,
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        headers={
            "Authorization": f"Bearer {key}",
            "Accept": "application/json, text/event-stream",
        },
    )


async def call(client: Client, key: str, name: str, arguments: dict[str, Any] | None = None) -> Any:
    reply = await rpc(client, key, "tools/call", {"name": name, "arguments": arguments or {}})
    assert reply.status_code == 200, reply.text
    return reply.json()["result"]


async def test_an_assistant_reads_with_a_key_and_can_not_change(connect: Connect) -> None:
    async with connect() as client:
        key = await make_key(client)
        await link(client)

        started = await rpc(
            client,
            key,
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1"},
            },
        )
        assert started.status_code == 200, started.text
        assert started.json()["result"]["serverInfo"]["name"] == "trading-harness"

        listed = (await rpc(client, key, "tools/list")).json()["result"]["tools"]
        names = {tool["name"] for tool in listed}
        assert {"get_broker_holdings", "get_paper_account", "get_stock_timeline"} <= names
        assert not names & {"draft_paper_order", "run_backtest", "propose_alert"}

        held = await call(client, key, "get_broker_holdings")
        assert not held.get("isError")
        assert "PRACTICE" not in held["content"][0]["text"]
        assert "made-up practice data" in held["content"][0]["text"]

        refused = await call(client, key, "draft_paper_order", {"symbol": "INFY"})
        assert refused["isError"] is True


async def test_only_a_key_opens_the_mcp_address(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD, harness_api_token="t" * 32) as client:
        three = await people(client)
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        # A signed-in browser, the script token and a made-up key are all turned away.
        assert code(await three["admin"].post(MCP, json=body)) == (401, "unauthorized")
        assert code(await rpc(client, "t" * 32, "tools/list")) == (401, "unauthorized")
        assert code(await rpc(client, "thmcp_made-up", "tools/list")) == (401, "unauthorized")

        key = await make_key(three["trader"])
        assert (await rpc(client, key, "tools/list")).status_code == 200
        # The key opens nothing else.
        other = await client.get("/api/v1/brokers", headers={"Authorization": f"Bearer {key}"})
        assert code(other) == (401, "unauthorized")
        assert code(await three["viewer"].post(KEYS, json={"name": "x"})) == (403, "forbidden")


async def test_a_key_is_its_makers_and_ends_with_them(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        three = await people(client)
        key = await make_key(three["trader"])
        await link(three["admin"])
        assert (await call(client, key, "get_broker_holdings"))["isError"] is True

        assert (await three["admin"].get(KEYS)).json()["keys"] == []
        [mine] = (await three["trader"].get(KEYS)).json()["keys"]
        assert "key" not in mine
        async with client.services.sessions() as session:
            row = await session.scalar(select(McpKeyRow))
        assert row is not None and key not in row.key_hash

        assert code(await three["admin"].delete(f"{KEYS}/{mine['id']}")) == (404, "not_found")
        assert (await three["trader"].delete(f"{KEYS}/{mine['id']}")).status_code == 200
        assert code(await rpc(client, key, "tools/list")) == (401, "unauthorized")

        key = await make_key(three["trader"])
        assert (await client.delete("/api/v1/users/a-trader")).status_code in (200, 204)
        assert code(await rpc(client, key, "tools/list")) == (401, "unauthorized")


async def test_a_key_runs_out(connect: Connect) -> None:
    async with connect() as client:
        key = await make_key(client)
        assert (await rpc(client, key, "tools/list")).status_code == 200
        await age(client, McpKeyRow, "expires_at", timedelta(days=91))
        assert code(await rpc(client, key, "tools/list")) == (401, "unauthorized")


async def test_a_new_password_removes_the_keys(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        three = await people(client)
        key = await make_key(three["trader"])
        new = {"current": PASSWORD, "new": "quite another long password"}
        changed = await three["trader"].post("/api/v1/account/password", json=new)
        assert changed.status_code in (200, 204), changed.text
        assert code(await rpc(client, key, "tools/list")) == (401, "unauthorized")


async def test_signing_out_everywhere_else_removes_the_keys(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        three = await people(client)
        other = await make_key(three["admin"])
        for person in (three["trader"], client):  # someone with an account, and the owner without
            key = await make_key(person)
            [mine] = [s for s in await sessions(person) if s["current"]]
            ended = await person.delete("/api/v1/account/sessions")
            assert ended.json() == {"ended": 0}
            assert code(await rpc(client, key, "tools/list")) == (401, "unauthorized")
            assert [s["id"] for s in await sessions(person)] == [mine["id"]]
        assert (await rpc(client, other, "tools/list")).status_code == 200  # somebody else's

        log = (await three["admin"].get("/api/v1/audit")).json()["entries"]
        assert "account.sign_out" in {entry["action"] for entry in log}


async def sessions(person: Client) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = (await person.get("/api/v1/account/sessions")).json()["sessions"]
    return found


async def test_ending_one_session_keeps_the_keys(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        trader = (await people(client))["trader"]
        await sign_in(client_for(client), "a-trader")
        key = await make_key(trader)
        [other] = [s for s in await sessions(trader) if not s["current"]]
        assert (await trader.delete(f"/api/v1/account/sessions/{other['id']}")).status_code == 204
        assert (await rpc(client, key, "tools/list")).status_code == 200


async def test_turning_on_two_step_sign_in_removes_the_keys(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        trader = (await people(client))["trader"]
        key = await make_key(trader)
        secret = (await trader.post("/api/v1/account/two-step")).json()["secret"]
        right = {"code": two_step.code_at(secret, int(time.time()) // 30)}
        wrong = {"code": "000000" if right["code"] != "000000" else "111111"}
        confirm = "/api/v1/account/two-step/confirm"
        assert code(await trader.post(confirm, json=wrong)) == (401, "wrong_code")
        assert (await rpc(client, key, "tools/list")).status_code == 200
        assert (await trader.post(confirm, json=right)).status_code == 200
        assert code(await rpc(client, key, "tools/list")) == (401, "unauthorized")


async def test_a_viewer_can_still_remove_a_key_made_before(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        three = await people(client)
        await make_key(three["trader"])
        await link(three["trader"])
        demoted = await client.patch("/api/v1/users/a-trader", json={"role": "viewer"})
        assert demoted.status_code == 200, demoted.text
        [mine] = (await three["trader"].get(KEYS)).json()["keys"]
        assert (await three["trader"].delete(f"{KEYS}/{mine['id']}")).status_code == 200
        assert (await three["trader"].delete("/api/v1/brokers/practice")).status_code == 200


async def test_a_key_from_before_the_first_account_stops_with_it(connect: Connect) -> None:
    async with connect() as client:
        key = await make_key(client)
        assert (await rpc(client, key, "tools/list")).status_code == 200
        first = {"name": "asha", "role": "admin", "password": PASSWORD, "temporary": False}
        assert (await client.post("/api/v1/users", json=first)).status_code == 201
        assert code(await rpc(client, key, "tools/list")) == (401, "unauthorized")
