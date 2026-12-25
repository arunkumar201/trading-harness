"""Who may do what: a role on every route, a recent login for the most sensitive ones."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from api_support import Client, Connect, FakeWorldMonitor, client_for
from fastapi import Depends, WebSocket
from fastapi.dependencies.models import Dependant
from fastapi.routing import iter_route_contexts
from harness.tools import Effect, Tool, ToolInput
from harness_api.app import create_app
from harness_api.auth.permissions import all_permissions
from harness_api.auth.roles import (
    VIEWER_TOOLS,
    RoleCheck,
    require_fresh_login,
    require_operator,
    require_person,
    require_role,
    role_for,
)
from harness_api.context import Caller, Role, set_caller
from harness_api.db import AuditRow, LoginSessionRow
from harness_api.http import ApiError
from harness_api.integrations.catalogue import catalogue
from harness_api.routes import may_run_tool
from harness_api.settings import Settings
from sqlalchemy import select, update

PASSWORD = "correct horse battery"
OWN = {"Origin": "http://localhost"}
FOREIGN = {"Origin": "http://evil.example"}
TOKEN = {"Authorization": "Bearer script-token"}
ORDER = {"symbol": "ZELQORA", "side": "BUY", "quantity": 1}
LIMITS = "/api/v1/paper/limits"
STATE = "/api/v1/paper/trading-state"
NOTHING_MORE = {
    "next": None,
    "setup": None,
    "seconds_left": None,
    "idle_seconds_left": None,
    "organisation": {"slug": "default", "name": "My organisation"},
    "operator": False,
    "company": False,
}
# These answer before anyone has signed in.
PUBLIC = {
    "GET /healthz",
    "GET /readyz",
    "GET /metrics",
    "GET /api/v1/session",
    "POST /api/v1/session",
    "DELETE /api/v1/session",
    "POST /api/v1/session/code",
    "POST /api/v1/join/look",
    "POST /api/v1/join",
    "GET /api/v1/session/ways",
    "POST /api/v1/session/forgot",
    "POST /api/v1/session/company",
    "POST /api/v1/session/company/finish",
}
# About the caller's own login. Everyone who is signed in may use them, whatever their role.
OWN_ACCOUNT = {
    "GET /api/v1/account",
    "POST /api/v1/account/password",
    "GET /api/v1/account/sessions",
    "DELETE /api/v1/account/sessions",
    "DELETE /api/v1/account/sessions/{session_id}",
    "POST /api/v1/account/two-step",
    "POST /api/v1/account/two-step/confirm",
    "DELETE /api/v1/account/two-step",
    "POST /api/v1/account/recovery-codes",
    "POST /api/v1/account/export",
    "POST /api/v1/account/close",
}
# What a viewer writes that isn't about their login: the stocks they watch, how their own screen is
# arranged, closing the guide, and ending what is their own.
VIEWER_WRITES = {
    "POST /api/v1/preferences/watchlist",
    "POST /api/v1/preferences/workspace",
    "POST /api/v1/guide",
    "POST /api/v1/notifications/read",
    # Ending what is their own: whoever is made a viewer must still be able to.
    "DELETE /api/v1/brokers/{broker}",
    "DELETE /api/v1/mcp-keys/{key_id}",
}
# Opens with a person's own key and no session, and only reads: tested in test_mcp.py.
MCP = "POST /api/v1/mcp"
RUN_TOOL = "POST /api/v1/tools/{name}"
# What is the same for every customer, so an operator of the server decides about it.
OPERATORS = {
    "GET /api/v1/integrations",
    "PATCH /api/v1/integrations/{id}",
    "POST /api/v1/integrations/{id}/test",
    "POST /api/v1/data/backfills",
    "POST /api/v1/data/backfills/{id}/cancel",
    "GET /api/v1/admin/models",
    "GET /api/v1/admin/models/{model_id}",
    "POST /api/v1/admin/models/trainings",
    "POST /api/v1/admin/models/trainings/{training_id}/cancel",
    "POST /api/v1/admin/models/{model_id}/stage",
    "GET /api/v1/admin/experiments",
    "GET /api/v1/admin/experiments/{run_id}",
}
ANY_LOGIN = {"GET /api/openapi.json", "HEAD /api/openapi.json"}


async def sign_in(client: Client, name: str | None = None, password: str = PASSWORD) -> Client:
    """The same browser, signed in as someone else."""
    body = {"password": password} | ({"name": name} if name else {})
    reply = await client.post("/api/v1/session", json=body, headers=OWN)
    assert reply.status_code == 204, reply.text
    client.headers.update(OWN)
    return client


async def people(client: Client) -> dict[str, Client]:
    """One signed-in browser for each role."""
    owner = await sign_in(client)
    for role in ("admin", "trader", "viewer"):
        person = {"name": f"a-{role}", "role": role, "password": PASSWORD, "temporary": False}
        assert (await owner.post("/api/v1/users", json=person)).status_code == 201
    return {
        role: await sign_in(client_for(client), f"a-{role}")
        for role in ("admin", "trader", "viewer")
    }


async def make_logins_old(client: Client) -> None:
    async with client.services.sessions.begin() as session:
        for row in await session.scalars(select(LoginSessionRow)):
            await session.execute(
                update(LoginSessionRow)
                .where(LoginSessionRow.id_hash == row.id_hash)
                .values(created_at=row.created_at - timedelta(minutes=6))
            )


def code(reply: Any) -> tuple[int, str]:
    return reply.status_code, reply.json()["error"]["code"]


# --- every route ------------------------------------------------------------------------------


def routes() -> dict[str, list[Any]]:
    """Every route the app has, a WebSocket included, with the checks that run before it."""
    return {
        f"{method} {route.path}": list(checks(getattr(route, "dependant", None)))
        for route in iter_route_contexts(create_app(Settings()).routes)
        for method in route.methods or ["SOCKET"]
    }


def checks(dependant: Dependant | None) -> Iterator[Any]:
    if dependant is not None:
        yield dependant.call
        for inner in dependant.dependencies:
            yield from checks(inner)


def roles_in(found: list[Any]) -> list[Role]:
    return [check.needed for check in found if isinstance(check, RoleCheck)]


def operators_only() -> set[str]:
    return {name for name, checks in routes().items() if require_operator in checks}


def test_every_platform_route_is_for_an_operator_alone() -> None:
    platform = {name for name in routes() if "/api/v1/platform/" in name}
    assert operators_only() == platform | OPERATORS
    assert len(platform) >= 11


async def test_no_role_makes_an_operator(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        for person in (await people(client)).values():
            for name in operators_only():
                method, path = name.split(" ")
                path = re.sub(r"{\w+}", "default", path)
                assert code(await person.request(method, path)) == (403, "forbidden"), name


def test_every_route_names_one_role() -> None:
    found = {name: roles_in(checks) for name, checks in routes().items()}
    assert len(found) > 25
    assert {name for name, roles in found.items() if not roles} == (
        PUBLIC | ANY_LOGIN | OWN_ACCOUNT
    )
    own = {name for name, checks in routes().items() if require_person in checks}
    assert own == OWN_ACCOUNT
    assert all(len(roles) <= 1 for roles in found.values())


def test_no_write_but_their_own_preferences_is_open_to_a_viewer() -> None:
    writes = {
        name: roles_in(checks)
        for name, checks in routes().items()
        if name not in PUBLIC | OWN_ACCOUNT | {RUN_TOOL, MCP} | operators_only()
        and not name.startswith(("GET ", "HEAD "))
    }
    assert len(writes) > 10
    assert {name for name, roles in writes.items() if Role.VIEWER in roles} == VIEWER_WRITES
    assert may_run_tool in routes()[RUN_TOOL]  # it asks for a role by tool, tested below


def test_what_needs_a_recent_login() -> None:
    fresh = {name for name, checks in routes().items() if require_fresh_login in checks}
    # What an integration adds is on its own permission line, which the next test compares.
    added = {
        route.replace(" ", " /api/v1", 1)
        for spec in catalogue().values()
        for line in spec.permissions
        for route in line.routes
    }
    # Starting trading again needs one too, but stopping doesn't, and they share a route.
    assert fresh - added == {
        "POST /api/v1/paper/limits",
        "POST /api/v1/paper/reset",
        "POST /api/v1/users",
        "PATCH /api/v1/users/{name}",
        "DELETE /api/v1/users/{name}",
        "DELETE /api/v1/users/{name}/sessions",
        "DELETE /api/v1/users/{name}/two-step",
        "POST /api/v1/platform/jobs/{key}/retry",
        "POST /api/v1/platform/jobs/{key}/cancel",
        "POST /api/v1/account/two-step",
        "DELETE /api/v1/account/two-step",
        "POST /api/v1/account/recovery-codes",
        "PATCH /api/v1/integrations/{id}",
        "POST /api/v1/integrations/{id}/test",
        "POST /api/v1/admin/models/trainings",
        "POST /api/v1/admin/models/trainings/{training_id}/cancel",
        "POST /api/v1/admin/models/{model_id}/stage",
        "POST /api/v1/account/export",
        "POST /api/v1/account/close",
        "POST /api/v1/admin/export",
        "POST /api/v1/billing/plan",
        "POST /api/v1/company-sign-in",
        "DELETE /api/v1/company-sign-in",
        "PUT /api/v1/alert-targets/email",
        "POST /api/v1/alert-targets/email/confirm",
        "PUT /api/v1/alert-targets/webhook",
        "PUT /api/v1/alert-targets/telegram",
        "PATCH /api/v1/alert-targets/{channel}",
        "DELETE /api/v1/alert-targets/{channel}",
        "POST /api/v1/alert-targets/{channel}/test",
        "POST /api/v1/webhooks",
        "PATCH /api/v1/webhooks/{webhook_id}",
        "DELETE /api/v1/webhooks/{webhook_id}",
        "POST /api/v1/webhooks/{webhook_id}/key",
        "POST /api/v1/webhooks/{webhook_id}/test",
        "POST /api/v1/webhooks/{webhook_id}/deliveries/{delivery_id}/again",
        "PUT /api/v1/platform/organisations/{slug}/plan",
        "POST /api/v1/invitations",
        "DELETE /api/v1/invitations/{invitation_id}",
        "POST /api/v1/users/{name}/link",
        "POST /api/v1/platform/organisations",
        "PATCH /api/v1/platform/organisations/{slug}",
        "POST /api/v1/platform/organisations/{slug}/invitation",
        "POST /api/v1/brokers/{broker}/connect",
        "POST /api/v1/mcp-keys",
    }


# --- roles ------------------------------------------------------------------------------------


async def test_every_write_checks_session_role_and_origin(connect: Connect) -> None:
    """401 without a session, 403 with too low a role, 403 from another site."""
    async with connect(harness_password=PASSWORD) as client:
        who = await people(client)
        stranger = client_for(client)
        for name in routes():
            method, path = name.split(" ")
            if name in PUBLIC | {MCP} or method in ("GET", "HEAD"):
                continue
            path = re.sub(r"{\w+}", "x", path)
            assert code(await stranger.request(method, path, headers=OWN)) == (401, "unauthorized")
            if name in OWN_ACCOUNT | VIEWER_WRITES:
                foreign = await who["viewer"].request(method, path, headers=FOREIGN)
                assert code(foreign) == (403, "forbidden") and "another site" in foreign.text
                continue
            assert code(await who["viewer"].request(method, path)) == (403, "forbidden"), name
            foreign = await who["admin"].request(method, path, headers=FOREIGN)
            assert code(foreign) == (403, "forbidden")
            assert "another site" in foreign.text


async def test_every_route_asks_each_role(connect: Connect) -> None:
    """Every route, called as each role: refused below the role it names and let in from there."""
    async with connect(harness_password=PASSWORD, research_in_api=False) as client:
        who = await people(client)
        asked = 0
        for name, found in routes().items():
            method, path = name.split(" ")
            if not (needed := roles_in(found)) or name in {RUN_TOOL, MCP}:
                continue
            if require_operator in found:
                continue
            path = re.sub(r"{\w+}", "nobody-0", path)
            for role in Role:
                allowed = role.covers(needed[0])
                if allowed and path.endswith("/stream"):
                    continue  # it would never end. test_auth_streams.py opens them
                if allowed and name.startswith("POST ") and "kill" not in path:
                    reply = await who[role].request(method, path, json={"no such field": 1})
                    assert reply.status_code in (404, 409, 410, 422), (name, role, reply.text)
                else:
                    reply = await who[role].request(method, path)
                refused = reply.status_code == 403 and code(reply)[1] == "forbidden"
                assert refused is not allowed, (name, role, reply.text)
                asked += 1
        assert asked > 120


def test_the_permission_list_says_what_the_routes_do() -> None:
    found = routes()
    listed = [
        (route.replace(" ", " /api/v1", 1), one)
        for one in all_permissions()
        for route in one.routes
    ]
    assert len({route for route, _ in listed}) == len(listed)
    for route, one in listed:
        assert roles_in(found[route]) == [one.needs], route
        assert one.recent_login is (require_fresh_login in found[route]), route
    writes = {
        name
        for name in found
        if name not in PUBLIC | OWN_ACCOUNT | {RUN_TOOL} | operators_only()
        and not name.startswith(("GET", "HEAD"))
    }
    assert writes <= {route for route, _ in listed}
    assert {route for route in found if "/users" in route} <= {route for route, _ in listed}


async def test_a_viewer_reads_and_a_trader_trades(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        who = await people(client)
        viewer, trader = who["viewer"], who["trader"]
        session = (await viewer.get("/api/v1/session")).json()
        assert session["seconds_left"] > session["idle_seconds_left"]
        assert session | {"seconds_left": None, "idle_seconds_left": None} == {
            "required": True,
            "authenticated": True,
            "role": "viewer",
            "name": "a-viewer",
            **NOTHING_MORE,
        }
        assert (await viewer.get("/api/v1/paper/account")).status_code == 200
        assert code(await viewer.get("/api/v1/users")) == (403, "forbidden")

        assert (await trader.post("/api/v1/paper/orders", json=ORDER)).json()["status"] == "OPEN"
        stop = {"state": "HALTED", "reason": "Stop"}
        assert (await trader.post(STATE, json=stop)).json()["trading_state"] == "HALTED"
        go = {"state": "ACTIVE", "reason": "Checked"}
        assert code(await trader.post(STATE, json=go)) == (403, "forbidden")
        release = {"engaged": False, "reason": "Checked"}
        again = await trader.post("/api/v1/paper/kill-switch", json=release)
        assert code(again) == (403, "forbidden")
        assert (await who["admin"].post(STATE, json=go)).json()["trading_state"] == "ACTIVE"


async def test_a_viewer_may_run_the_tools_that_only_read(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        who = await people(client)
        viewer, trader = who["viewer"], who["trader"]
        read = {"arguments": {"symbol": "ZELQORA"}}
        reply = await viewer.post("/api/v1/tools/get_price_history", json=read)
        assert reply.status_code == 200 and reply.json()["data"]
        tools = (await viewer.get("/api/v1/tools")).json()["tools"]
        changing = {tool["name"] for tool in tools if tool["effect"] != "read"}
        assert {"draft_paper_order", "cancel_paper_order", "start_research"} <= changing
        # A backtest changes no account, but its own route needs a trader too. It is saved.
        for name in (*changing, "run_backtest", "no_such_tool"):
            refused = await viewer.post(f"/api/v1/tools/{name}", json={"arguments": {}})
            assert code(refused) == (403, "forbidden"), name
        reply = await trader.post("/api/v1/tools/draft_paper_order", json={"arguments": ORDER})
        assert reply.status_code == 200


async def test_a_script_is_a_trader(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD, harness_api_token="script-token") as client:
        session = (await client.get("/api/v1/session", headers=TOKEN)).json()
        assert (session["authenticated"], session["role"]) == (True, "trader")
        assert code(await client.get("/api/v1/users", headers=TOKEN)) == (403, "forbidden")
        assert code(await client.post(LIMITS, json={}, headers=TOKEN)) == (403, "forbidden")


# --- tools ------------------------------------------------------------------------------------

# Every tool the app has is in one of these two. A new one fails the test until someone decides.
READS: dict[str, dict[str, Any]] = {
    "list_instruments": {},
    "plan_research": {"symbol": "ZELQORA"},
    "get_price_history": {"symbol": "ZELQORA"},
    "get_market_overview": {},
    "get_market_regime": {},
    "get_quote": {"symbol": "ZELQORA"},
    "get_live_analysis": {"symbol": "ZELQORA"},
    "scan_live_analysis": {},
    "get_analysis_events": {},
    "get_company_announcements": {"symbol": "ZELQORA"},
    "get_stock_timeline": {"symbol": "ZELQORA"},
    "get_world_events": {},
    "get_world_market_data": {},
    "get_stock_news": {"symbol": "ZELQORA"},
    "get_event_impacts": {},
    "get_research_report": {"run_id": "nosuch"},
    "get_backtest": {"run_id": "nosuch"},
    "list_research_runs": {},
    "get_paper_account": {},
    "get_paper_performance": {},
    "get_service_status": {},
    "list_alerts": {},
    "list_notifications": {},
    "get_stock_forecast": {"symbol": "ZELQORA"},
    "get_broker_holdings": {},
    "get_forecast_rankings": {},
    "get_daily_leads": {},
    "get_lead_record": {},
    "screen_stocks": {"presets": ["near_high"]},
}
WRITES: dict[str, dict[str, Any]] = {
    "run_backtest": {},
    "start_backtest": {},
    "get_factor_ic": {},
    "draft_paper_order": ORDER,
    "cancel_paper_order": {"order_id": "nosuch"},
    "start_research": {"symbol": "ZELQORA"},
    "cancel_research": {"run_id": "nosuch"},
    "replay_backtest": {},
    "create_alert": {},
    "set_alert_enabled": {},
    "delete_alert": {},
    "mark_notifications_read": {},
    "list_audit_log": {},
    "propose_alert": {},
    "propose_watchlist_change": {},
    "load_skill": {"name": "none"},
    "propose_memory": {"fact": "I am patient."},
    "propose_schedule": {"text": "Check my watchlist"},
}


async def test_a_viewer_runs_the_tools_that_only_read(connect: Connect) -> None:
    options = {"worldmonitor": FakeWorldMonitor("down"), "harness_password": PASSWORD}
    async with connect(research_in_api=False, **options) as client:
        found = [tool.name for tool in client.services.registry.tools()]
        assert sorted(found) == sorted([*READS, *WRITES])
        assert set(READS) == VIEWER_TOOLS

        who = await people(client)

        async def run(role: str, name: str, arguments: dict[str, Any]) -> Any:
            body = {"arguments": arguments}
            return await who[role].post(f"/api/v1/tools/{name}", json=body)

        for name, arguments in READS.items():
            reply = await run("viewer", name, arguments)
            # 400 is the tool's own answer, such as a service that isn't connected: it did run.
            assert reply.status_code in (200, 400), (name, reply.text)
        for name, arguments in WRITES.items():
            assert code(await run("viewer", name, arguments)) == (403, "forbidden"), name
            assert code(await run("viewer", name, {"no": 1})) == (403, "forbidden"), name
        assert (await run("viewer", "list_research_runs", {})).json()["data"]["runs"] == []
        for role in ("trader", "admin"):
            for name in ("start_research", "draft_paper_order"):
                assert (await run(role, name, WRITES[name])).status_code == 200, (role, name)
        assert code(await run("viewer", "nosuch", {})) == (403, "forbidden")
        # One that is turned off is off for everyone, and more rights would not help.
        client.services.registry.switch_off("worldmonitor")
        for role in ("viewer", "trader"):
            reply = await run(role, "get_world_market_data", {})
            assert code(reply) == (400, "tool_error") and "isn't connected" in reply.text
        assert code(await run("trader", "nosuch", {})) == (404, "not_found")

        # The chat can run any tool and costs model money, so it stays with traders.
        ask = {"conversation_id": None, "message": "/research ZELQORA"}
        assert code(await who["viewer"].post("/api/v1/chat", json=ask)) == (403, "forbidden")


@pytest.mark.parametrize("effect", [Effect.SIMULATE, Effect.ACT, Effect.ADMIN])
def test_a_tool_that_starts_to_write_is_closed_to_viewers(effect: Effect) -> None:
    async def never(_: Any) -> Any:
        raise AssertionError

    tool = Tool("get_quote", "", ToolInput, never)
    assert role_for(tool) is Role.VIEWER
    assert role_for(replace(tool, effect=effect)) is Role.TRADER
    assert role_for(replace(tool, name="get_new_thing")) is Role.TRADER


# --- limits -----------------------------------------------------------------------------------


async def test_only_an_admin_with_a_recent_login_changes_limits(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        who = await people(client)
        limits = (await who["admin"].get("/api/v1/paper/account")).json()["limits"]
        body = {"limits": {**limits, "max_quantity": 5}, "reason": "Smaller orders"}
        assert code(await who["trader"].post(LIMITS, json=body)) == (403, "forbidden")

        changed = (await who["admin"].post(LIMITS, json=body)).json()["limits"]
        assert (changed["max_quantity"], changed["version"]) == (5, limits["version"] + 1)
        order = {**ORDER, "quantity": 6}
        refused = (await who["trader"].post("/api/v1/paper/orders", json=order)).json()
        assert refused["status"] == "REJECTED"
        async with client.services.sessions() as session:
            row = await session.scalar(select(AuditRow).where(AuditRow.action == "limits.change"))
        assert row is not None and row.before and row.after
        assert row.actor.startswith("session:a-admin:") and row.reason == "Smaller orders"
        assert '"max_quantity":100000' in row.before and '"max_quantity":5' in row.after

        # Someone who still has the old limits on screen can't undo the change by accident.
        stale = {**body, "limits": {**body["limits"], "max_quantity": 6}}
        assert code(await who["admin"].post(LIMITS, json=stale)) == (409, "conflict")
        # One left out would go back to its default.
        few = {"limits": {"version": 2, "max_quantity": 7}, "reason": "x"}
        assert code(await who["admin"].post(LIMITS, json=few)) == (422, "invalid_request")

        await make_logins_old(client)
        body["limits"] = {**changed, "max_quantity": 9}
        assert code(await who["admin"].post(LIMITS, json=body)) == (403, "fresh_login_required")
        await sign_in(who["admin"], "a-admin")
        assert (await who["admin"].post(LIMITS, json=body)).json()["limits"]["max_quantity"] == 9


async def test_no_other_code_can_change_limits(client: Client) -> None:
    """The last line of defence, for code that doesn't come in through the route."""
    paper = client.services.paper
    limits = (await paper.snapshot()).limits
    for who in (
        Caller(),
        Caller("token", role=Role.TRADER),
        Caller("session", role=Role.TRADER, fresh=True),
        Caller("session", role=Role.ADMIN),
        Caller("session", role=Role.ADMIN, fresh=True, conversation="c1"),
    ):
        set_caller(who)
        with pytest.raises(ApiError) as refused:
            await paper.apply(
                lambda account: account.set_limits(limits, operator="x", reason="x"), "x"
            )
        assert refused.value.status == 403
    set_caller(Caller())
    assert (await paper.snapshot()).limits.version == limits.version


# --- WebSocket --------------------------------------------------------------------------------


async def shake_hands(client: Client, *headers: tuple[bytes, bytes]) -> str:
    """What the server answers to a WebSocket handshake."""
    sent: list[Any] = []

    async def receive() -> Any:
        return {"type": "websocket.connect"}

    async def send(message: Any) -> None:
        sent.append(message["type"])

    scope = {
        "type": "websocket",
        "scheme": "ws",
        "path": "/api/v1/test-socket",
        "query_string": b"",
        "headers": [(b"host", b"localhost"), *headers],
        "client": ("127.0.0.1", 5000),
        "subprotocols": [],
    }
    await client._transport.app(scope, receive, send)  # type: ignore[attr-defined]
    return str(sent[0])


async def test_a_websocket_needs_our_origin_a_session_and_a_role(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        who = await people(client)
        app = client._transport.app  # type: ignore[attr-defined]

        async def talk(socket: WebSocket) -> None:
            await socket.accept()

        app.router.add_api_websocket_route(
            "/api/v1/test-socket", talk, dependencies=[Depends(require_role(Role.TRADER))]
        )

        def cookie(role: str) -> tuple[bytes, bytes]:
            return b"cookie", f"harness_session={who[role].cookies['harness_session']}".encode()

        ours = (b"origin", b"http://localhost")
        assert await shake_hands(client, ours, cookie("trader")) == "websocket.accept"
        for headers in (
            (ours,),  # no session
            (cookie("trader"),),  # no origin
            ((b"origin", b"http://evil.example"), cookie("trader")),
            ((b"origin", b"http://localhost.evil.example"), cookie("trader")),
        ):
            assert await shake_hands(client, *headers) == "websocket.close"
        assert await shake_hands(client, ours, cookie("viewer")) == "websocket.close"


# --- secrets ----------------------------------------------------------------------------------


async def test_no_password_or_session_id_is_logged(
    connect: Connect, capfd: pytest.CaptureFixture[str]
) -> None:
    async with connect(harness_password=PASSWORD, log_level="DEBUG") as client:
        await sign_in(client)
        secret, typed = "a quiet new secret", "typed in the wrong box"
        person = {"name": "asha", "role": "admin", "password": secret, "temporary": False}
        assert (await client.post("/api/v1/users", json=person)).status_code == 201
        await client.patch(
            "/api/v1/users/asha", json={"password": secret + "!", "temporary": False}
        )
        await client.post("/api/v1/users", json={"name": "x", "role": "none", "password": typed})
        for body in ({"name": typed, "password": typed}, {"name": "asha", "password": typed}):
            assert (await client.post("/api/v1/session", json=body)).status_code == 401
        sessions = [client.cookies["harness_session"]]
        await sign_in(client, "asha", secret + "!")
        sessions.append(client.cookies["harness_session"])
        async with client.services.sessions() as session:
            rows = (await session.scalars(select(AuditRow))).all()
    out = capfd.readouterr()
    kept = out.out + out.err + "".join(f"{row.before}{row.after}{row.reason}" for row in rows)
    assert '"event":"request"' in kept
    for private in (PASSWORD, secret, typed, "$argon2id$", *sessions):
        assert private not in kept
