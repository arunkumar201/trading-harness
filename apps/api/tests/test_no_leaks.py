"""Calls every route and every chat tool as one customer and looks for anything of the other's.

A new route with an id in its address must get an id of the other customer in ``their_ids``, or
this fails. So must a new route that needs a body, in ``BODIES``.

On SQLite only the filter in the code keeps them apart. On PostgreSQL row security does too, as on
a server.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from api_support import Client, Connect
from harness_api.context import Caller, Role, acting_as
from harness_api.db import IntegrationRow
from harness_monitoring.clock import SystemClock
from harness_monitoring.notify.webhook import SignedPost, Streams
from test_organisations import BETA, ORDER, OTHER_PASSWORD, two

MARK = "zzmark"
PERSON = f"{MARK}-person"
V1 = "/api/v1"

# Streams never end, and the rest would end this session or belongs to whoever runs the server:
# ``test_auth_roles.OPERATORS`` lists those, which no customer's admin may call. A test of a lead
# rule is the same for every organisation: market prices and no customer's data.
NOT_HERE = re.compile(
    r"/stream$|/session$|/platform/|/tools/\{name\}$|/account/(sessions|close)$"
    r"|/integrations/\{id\}|/data/backfills/\{id\}|/admin/(models|experiments)/|/leads/rule-tests/"
)
# Several kinds of things are called ``run_id``. Any other path means a backtest.
RUNS = {"/research/runs/": "research_run", "/factor-runs/": "factor_run"}
# Off by default, and off they would refuse everything.
SWITCHED_ON = ("vibe_factors", "live_analysis", "ai_research")
BODIES: dict[str, dict[str, Any]] = {
    "PATCH /users/{name}": {"role": "viewer"},
    "PATCH /chat/conversations/{conversation_id}": {"title": "Mine now"},
    "POST /paper/drafts/{draft_id}/confirm": {"draft_hash": "0" * 64},
    "POST /users/{name}/link": {},
    "POST /research/backtests/{run_id}/cancel": {},
    "POST /factor-runs/{run_id}/cancel": {},
    "PATCH /alert-targets/{channel}": {"enabled": False},
    "POST /alert-targets/{channel}/test": {},
    "POST /brokers/{broker}/connect": {},
    "POST /brokers/{broker}/callback": {"state": "x", "code": "x"},
    "PUT /goals/{goal_id}": {
        "text": "Check it",
        "at": "18:00",
        "weekdays": [],
        "ends_on": "2099-01-01",
    },
    "PATCH /goals/{goal_id}": {"paused": True},
    "PATCH /paper/orders/{order_id}": {"quantity": 1},
    "PUT /assistant/skills/{skill_id}": {"name": "x", "description": "x", "body": "x"},
    "POST /goals/{goal_id}/runs": {},
    "PATCH /webhooks/{webhook_id}": {"enabled": False},
    "POST /webhooks/{webhook_id}/key": {},
    "POST /webhooks/{webhook_id}/test": {},
    "POST /webhooks/{webhook_id}/deliveries/{delivery_id}/again": {},
}


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.integration)])
def database_url(request: pytest.FixtureRequest, tmp_path: Path) -> str:
    if request.param == "postgres":
        return str(request.getfixturevalue("postgres_as_app"))
    return f"sqlite+aiosqlite:///{tmp_path / 'data' / 'test.db'}"


async def turn_on(client: Client) -> None:
    async with client.services.sessions.begin() as session:
        for integration in SWITCHED_ON:
            session.add(
                IntegrationRow(
                    id=integration,
                    enabled=True,
                    settings={},
                    revision=1,
                    updated_by="test",
                    updated_at=datetime.now(UTC),
                )
            )
    await client.services.integrations.apply()
    assert all(client.services.integrations.is_on(one) for one in SWITCHED_ON)


async def _nobody(address: str, port: int, host: str) -> Streams:
    raise ConnectionRefusedError


async def their_ids(client: Client) -> tuple[dict[str, str], dict[str, str]]:
    """One of everything of the other customer: ids for addresses, and ids for tools."""

    async def post(path: str, body: dict[str, Any]) -> dict[str, Any]:
        answer = await client.post(V1 + path, json=body)
        assert answer.is_success, (path, answer.text)
        return dict(answer.json()) if answer.content else {}

    async def tool(name: str, /, **arguments: Any) -> dict[str, Any]:
        return dict((await post(f"/tools/{name}", {"arguments": arguments}))["data"])

    with acting_as(Caller(organisation_id=BETA)):
        await client.services.logins.users.add(PERSON, Role.TRADER, OTHER_PASSWORD)
        await client.services.ledger.reserve("chat", f"{MARK}-ai", 10, 10)
    chat = dict(await client.ask(f"{MARK} show the market overview"))
    layout = {
        "version": 1,
        "name": MARK,
        "panels": ["watchlist"],
        "sizes": {"columns": {"left": 40, "centre": 60}},
        "chart": {"timeframe": "15m", "style": "line", "indicators": {"rsi": False}},
    }
    await post("/preferences/layouts", layout)
    order = {"symbol": "ZELQORA", "side": "BUY", "quantity": 3, "client_order_id": uuid.uuid4().hex}
    level = {"kind": "price_level", "side": "above", "level": "0.05"}
    alert = await tool("create_alert", name=MARK, instrument_id="NSE:ZELQORA", trigger=level)
    draft = await tool("draft_paper_order", **ORDER)
    link = await post("/invitations", {"role": "viewer"})
    factor = (await client.get(f"{V1}/factors")).json()["factors"][0]["id"]
    research = (await tool("start_research", symbol="ZELQORA", question=MARK))["run_id"]
    bot = {"bot_token": f"99999:{MARK}{'x' * 30}", "chat_id": f"@{MARK}"}
    assert (await client.put(f"{V1}/alert-targets/telegram", json=bot)).is_success
    # A name that leads to a public address, where nobody answers.
    client.services.webhooks._post = client.services.webhook_sender._post = SignedPost(
        SystemClock(), resolve=lambda *_: ["93.184.215.14"], connect=_nobody
    )
    hook = {"url": f"https://{MARK}.test/", "events": ["order.filled.v1"], "name": MARK}
    webhook = await post("/webhooks", hook)
    delivery = await post(f"/webhooks/{webhook['id']}/test", {})
    key = await post("/mcp-keys", {"name": MARK})
    login = await post("/brokers/practice/connect", {})
    await post("/brokers/practice/callback", {"state": login["state"], "code": "practice"})
    today = client.services.goals._clock().date().isoformat()
    goal = {"text": f"{MARK} my watchlist", "at": "18:00", "weekdays": [], "ends_on": today}
    goals = (await post("/goals", goal))["goals"]
    sessions = (await client.get(f"{V1}/account/sessions")).json()["sessions"]
    skill = {"name": MARK, "description": MARK, "body": MARK}
    skills = (await post("/assistant/skills", skill))["skills"]
    facts = (await post("/assistant/memory", {"fact": MARK}))["facts"]
    files = f"{V1}/chat/attachments?name={MARK}.txt"
    attachment = (await client.post(files, content=MARK.encode())).json()
    addresses = {
        "conversation_id": chat["conversation"]["id"],
        "run_id": (await post("/research/backtests", {"strategy": "momentum"}))["id"],
        "research_run": research,
        "factor_run": (await post("/factor-runs", {"factor": factor}))["id"],
        "order_id": (await post("/paper/orders", order))["id"],
        "draft_id": draft["draft"]["id"],
        "invitation_id": link["id"],
        "session_id": sessions[0]["id"],
        "name": PERSON,
        "channel": "telegram",
        "goal_id": goals[0]["id"],
        "skill_id": skills[0]["id"],
        "fact_id": facts[0]["id"],
        "attachment_id": attachment["id"],
        "broker": "practice",
        "key_id": key["id"],
        "webhook_id": webhook["id"],
        "delivery_id": delivery["delivery_id"],
    }
    tools = {
        "alert_id": alert["alert"]["id"],
        "run_id": research,
        "secret": link["secret"],
    }
    return addresses, tools


async def test_no_route_and_no_tool_shows_or_changes_the_others(connect: Connect) -> None:
    secret = "k" * 40
    # Without live prices an alert can't be made.
    async with two(connect, alert_targets_secret=secret, live_sample_ticks_per_second=1) as (
        first,
        other,
    ):
        await turn_on(first)
        first.services.limits._message = 1000  # each route is called, one after the other
        addresses, for_tools = await their_ids(other)
        # The names of a channel and of a broker are the same for everyone.
        theirs = {*addresses.values(), *for_tools.values(), MARK, BETA}
        theirs -= {addresses["channel"], addresses["broker"]}

        async def seen_by_them() -> list[Any]:
            paths = (
                *("paper/orders", "users", "invitations", "chat/conversations", "audit"),
                *("alert-targets", "factor-runs", "admin/ai-usage"),
                *("goals", "brokers", "mcp-keys", "assistant/skills", "assistant/memory"),
                "webhooks",
            )
            return [(await other.get(f"{V1}/{path}")).json() for path in paths]

        before = await seen_by_them()

        def look(what: str, sent: object, answer: str) -> None:
            found = {
                each for each in theirs if each.lower() in answer.lower() and each not in str(sent)
            }
            assert not found, what

        app = first._transport.app  # type: ignore[attr-defined]
        for path, methods in app.openapi()["paths"].items():
            if NOT_HERE.search(path):
                continue
            # A stock and a macro series (``id``) are the same for everyone.
            names = set(re.findall(r"\{(\w+)\}", path)) - {"symbol", "id"}
            assert names <= addresses.keys(), f"{path} needs an id in their_ids"
            run = next((kind for part, kind in RUNS.items() if part in path), "run_id")
            address = path.format(
                **addresses | {"run_id": addresses[run]}, symbol="ZELQORA", id="brent"
            )
            for method in map(str.upper, methods):
                key = f"{method} {path.removeprefix(V1)}"
                if names and method in {"POST", "PATCH", "PUT"}:
                    assert key in BODIES, f"{key} needs a body in BODIES"
                body = None if method in {"GET", "DELETE"} else BODIES.get(key, {})
                answer = await first.request(method, address, json=body)
                look(key, (address, body), answer.text)
                if names == {"broker"}:  # about the caller's own link to that broker
                    assert answer.status_code in (200, 404, 409), (key, answer.text)
                elif names:
                    assert answer.status_code == 404, (key, answer.text)

        look("search", MARK, (await first.get(f"{V1}/chat/conversations?search={MARK}")).text)
        for tool in (await first.get(f"{V1}/tools")).json()["tools"]:
            asked: list[dict[str, str]] = [{}, *({k: v} for k, v in for_tools.items())]
            for arguments in (*asked, {"run_id": addresses["run_id"]}, {"symbol": "ZELQORA"}):
                answer = await first.post(
                    f"{V1}/tools/{tool['name']}", json={"arguments": arguments}
                )
                look(tool["name"], arguments, answer.text)

        assert await seen_by_them() == before
