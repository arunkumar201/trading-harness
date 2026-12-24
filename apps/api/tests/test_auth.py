from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from api_support import Client, Connect, client_for, database_down
from harness_api.context import Caller, Role
from harness_api.db import LoginSessionRow
from sqlalchemy import select, update

PASSWORD = "correct horse battery"
SESSION = "/api/v1/session"
ACCOUNT = "/api/v1/paper/account"
ORDERS = "/api/v1/paper/orders"
ORDER = {"symbol": "ZELQORA", "side": "BUY", "quantity": 1}
OWN = {"Origin": "http://localhost"}
NOTHING_MORE = {
    "next": None,
    "setup": None,
    "seconds_left": None,
    "idle_seconds_left": None,
    "organisation": None,
    "operator": False,
    "company": False,
}
# Whoever signs in with the password from the settings also runs the platform.
AS_OWNER = {
    "organisation": {"slug": "default", "name": "My organisation"},
    "operator": True,
}


async def log_in(client: Client, password: str = PASSWORD) -> httpx.Response:
    return await client.post(SESSION, json={"password": password}, headers=OWN)


async def age(client: Client, **by: timedelta) -> None:
    """Move the given times of every session into the past."""
    async with client.services.sessions.begin() as session:
        row = (await session.scalars(select(LoginSessionRow))).one()
        await session.execute(
            update(LoginSessionRow).values(
                {name: getattr(row, name) - amount for name, amount in by.items()}
            )
        )


# --- login ------------------------------------------------------------------------------------


async def test_login_and_logout(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        assert (await client.get(SESSION)).json() == {
            "required": True,
            "authenticated": False,
            "role": None,
            "name": None,
            **NOTHING_MORE,
        }
        assert (await client.get(ACCOUNT)).status_code == 401
        wrong = await log_in(client, "wrong password")
        assert (wrong.status_code, wrong.json()["error"]["code"]) == (401, "wrong_password")
        assert "set-cookie" not in wrong.headers

        reply = await log_in(client)
        assert reply.status_code == 204 and reply.content == b""
        cookie = reply.headers["set-cookie"].lower()
        assert cookie.startswith("harness_session=")
        assert "httponly" in cookie and "samesite=strict" in cookie and "path=/" in cookie
        assert "secure" not in cookie  # localhost has no TLS
        now = (await client.get(SESSION)).json()
        assert now["seconds_left"] > now["idle_seconds_left"]
        assert now | {"seconds_left": None, "idle_seconds_left": None} == {
            "required": True,
            "authenticated": True,
            "role": "admin",
            "name": None,
            **NOTHING_MORE,
            **AS_OWNER,
            "setup": "open",  # there is no user yet, and the owner may make the first
        }
        assert (await client.get(ACCOUNT)).status_code == 200

        value = client.cookies["harness_session"]
        assert len(value) >= 43  # 256 random bits
        async with client.services.sessions() as session:
            (row,) = (await session.scalars(select(LoginSessionRow))).all()
        assert value not in (row.id_hash, *map(str, vars(row).values()))

        assert (await client.delete(SESSION, headers=OWN)).status_code == 204
        assert "harness_session" not in client.cookies
        stolen = {"Cookie": f"harness_session={value}"}
        assert (await client.get(ACCOUNT, headers=stolen)).status_code == 401


async def test_the_cookie_is_secure_away_from_localhost(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        other = client_for(client, "https://harness.example")
        reply = await other.post(
            SESSION, json={"password": PASSWORD}, headers={"Origin": "https://harness.example"}
        )
        assert "secure" in reply.headers["set-cookie"].lower()
        assert "max-age" in reply.headers["strict-transport-security"]
        assert (await other.get(ACCOUNT)).status_code == 200


async def test_login_gives_a_new_session_and_ends_the_old_one(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        await log_in(client)
        first = client.cookies["harness_session"]
        await log_in(client)
        assert client.cookies["harness_session"] != first
        client.cookies.clear()
        old = {"Cookie": f"harness_session={first}"}
        assert (await client.get(ACCOUNT, headers=old)).status_code == 401
        planted = {"Cookie": "harness_session=chosen-by-someone", **OWN}
        reply = await client.post(SESSION, json={"password": PASSWORD}, headers=planted)
        assert "chosen-by-someone" not in reply.headers["set-cookie"]


@pytest.mark.parametrize(
    "ages",
    [
        {"last_seen_at": timedelta(minutes=61)},
        {"expires_at": timedelta(hours=13)},
    ],
)
async def test_sessions_end(connect: Connect, ages: dict[str, timedelta]) -> None:
    async with connect(harness_password=PASSWORD) as client:
        await log_in(client)
        await age(client, **ages)
        assert (await client.get(ACCOUNT)).status_code == 401


async def test_use_keeps_a_session_alive(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        await log_in(client)
        await age(client, last_seen_at=timedelta(minutes=59))
        assert (await client.get(ACCOUNT)).status_code == 200
        async with client.services.sessions() as session:
            seen = await session.scalar(select(LoginSessionRow.last_seen_at))
        assert seen is not None and datetime.now(UTC) - seen < timedelta(minutes=1)


async def test_a_session_survives_a_restart_but_not_a_new_password(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        await log_in(client)
        cookie = {"Cookie": f"harness_session={client.cookies['harness_session']}"}
    async with connect(harness_password=PASSWORD) as client:
        assert (await client.get(ACCOUNT, headers=cookie)).status_code == 200
    async with connect(harness_password="another long password") as client:
        assert (await client.get(ACCOUNT, headers=cookie)).status_code == 401


async def test_login_tries_are_limited_without_redis(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        for _ in range(5):
            assert (await log_in(client, "nope nope nope")).status_code == 401
        limited = await log_in(client)  # even the right password waits
        assert limited.status_code == 429 and limited.headers["retry-after"] == "900"
        # Another person is not locked out.
        assert (await log_in(client_for(client, address="10.0.0.9"))).status_code == 204
    async with connect(harness_password=PASSWORD) as client:
        assert (await log_in(client)).status_code == 429  # a restart doesn't reset it


async def test_login_tries_have_a_total_limit(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD, login_attempts_total=3) as client:
        replies = [
            (await log_in(client_for(client, address=f"10.0.0.{i}"), "nope nope")).status_code
            for i in range(4)
        ]
        assert replies == [401, 401, 401, 429]


async def test_login_needs_a_password_to_be_set(connect: Connect) -> None:
    async with connect() as client:
        assert (await client.get(SESSION)).json() == {
            "required": False,
            "authenticated": True,
            "role": "admin",
            "name": None,
            **NOTHING_MORE,
            "operator": True,
            "setup": "open",
        }
        reply = await log_in(client)
        assert reply.status_code == 409 and "first account" in reply.json()["error"]["message"]
    with pytest.raises(ValueError, match="12 characters"):
        async with connect(harness_password="short"):
            pass


# --- where a request comes from ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("origin", "status"),
    [
        ("http://localhost", 200),
        ("http://localhost:80", 200),
        ("http://localhost:3100", 200),  # in CORS_ORIGINS
        (None, 403),
        ("null", 403),
        ("", 403),
        ("http://evil.example", 403),
        ("http://localhost.evil.example", 403),
        ("http://localhost:9999", 403),
        ("http://user@localhost", 403),
        ("http://localhost:x", 403),
        ("file://localhost", 403),
    ],
)
async def test_writes_with_a_cookie_need_our_origin(
    connect: Connect, origin: str | None, status: int
) -> None:
    async with connect(harness_password=PASSWORD) as client:
        await log_in(client)
        headers = {} if origin is None else {"Origin": origin}
        reply = await client.post(ORDERS, json=ORDER, headers=headers)
        assert reply.status_code == status
        out = await client.delete(SESSION, headers=headers)
        assert out.status_code == (204 if status == 200 else 403)


async def test_two_origins_and_downgrades_are_refused(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        await log_in(client)
        two = [("Origin", "http://localhost"), ("Origin", "http://evil.example")]
        assert (await client.post(ORDERS, json=ORDER, headers=two)).status_code == 403
        secure = client_for(client, "https://harness.example")
        plain = {"Origin": "http://harness.example"}
        reply = await secure.post(SESSION, json={"password": PASSWORD}, headers=plain)
        assert reply.status_code == 403


async def test_a_token_needs_no_origin(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD, harness_api_token="script-token") as client:
        token = {"Authorization": "Bearer script-token"}
        assert (await client.post(ORDERS, json=ORDER, headers=token)).status_code == 200
        await log_in(client)
        wrong = {"Authorization": "Bearer nope", **OWN}
        assert (await client.post(ORDERS, json=ORDER, headers=wrong)).status_code == 401


# --- no password and no token -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("base_url", "address", "headers", "allowed"),
    [
        ("http://localhost:8000", "127.0.0.1", {}, True),
        ("http://127.0.0.1:8000", "127.0.0.1", {}, True),
        ("http://[::1]:8000", "::1", {}, True),
        ("http://localhost", "::ffff:127.0.0.1", {}, True),
        ("http://localhost", "192.168.1.20", {}, False),
        ("http://rebind.evil.example", "127.0.0.1", {}, False),  # DNS rebinding
        ("http://localhost.evil.example", "127.0.0.1", {}, False),
        ("http://localhost", "127.0.0.1", {"X-Forwarded-For": "203.0.113.7"}, False),
    ],
)
async def test_an_open_api_only_answers_this_machine(
    client: Client, base_url: str, address: str, headers: dict[str, str], allowed: bool
) -> None:
    other = client_for(client, base_url, address)
    reply = await other.get(ACCOUNT, headers=headers)
    assert reply.status_code == (200 if allowed else 403)
    if not allowed:
        assert "first account" in reply.json()["error"]["message"]
    assert (await other.get(SESSION, headers=headers)).json() == {
        "required": False,
        "authenticated": allowed,
        "role": "admin" if allowed else None,
        "name": None,
        **NOTHING_MORE,
        "operator": allowed,
        "setup": "open" if allowed else "closed",
    }
    assert (await other.get("/healthz")).status_code == 200


async def test_another_site_cannot_write_to_an_open_api(client: Client) -> None:
    evil = {"Origin": "http://evil.example"}
    assert (await client.post(ORDERS, json=ORDER, headers=evil)).status_code == 403


async def test_an_open_api_can_be_allowed_on_purpose(connect: Connect) -> None:
    async with connect(allow_open_api=True) as client:
        other = client_for(client, "http://harness.lan", "192.168.1.20")
        assert (await other.get(ACCOUNT)).status_code == 200


# --- starting trading again -------------------------------------------------------------------


async def test_only_a_fresh_login_starts_trading_again(connect: Connect) -> None:
    path = "/api/v1/paper/trading-state"
    go: dict[str, Any] = {"state": "ACTIVE", "reason": "Checked"}
    async with connect(harness_password=PASSWORD, harness_api_token="script-token") as client:
        token = {"Authorization": "Bearer script-token"}
        halt = {"state": "HALTED", "reason": "Stop"}
        assert (await client.post(path, json=halt, headers=token)).status_code == 200
        for body in (go, {"state": "REDUCING", "reason": "x"}):
            refused = await client.post(path, json=body, headers=token)
            assert (refused.status_code, refused.json()["error"]["code"]) == (403, "forbidden")
        release = {"engaged": False, "reason": "x"}
        kill = await client.post("/api/v1/paper/kill-switch", json=release, headers=token)
        assert kill.status_code == 403

        await log_in(client)
        await age(client, created_at=timedelta(minutes=6))
        old = await client.post(path, json=go, headers=OWN)
        assert (old.status_code, old.json()["error"]["code"]) == (403, "fresh_login_required")
        await log_in(client)
        assert (await client.post(path, json=go, headers=OWN)).json()["trading_state"] == "ACTIVE"


@pytest.mark.parametrize(
    ("who", "kind", "admin", "fresh"),
    [
        (Caller("session", role=Role.ADMIN, fresh=True), "PERSON", True, True),
        (Caller("session", role=Role.ADMIN), "PERSON", True, False),
        (Caller("session", role=Role.TRADER, fresh=True), "PERSON", False, True),
        (Caller("session", role=Role.VIEWER), "PERSON", False, False),
        (Caller("session", fresh=True), "PERSON", False, True),
        (Caller("local", role=Role.ADMIN, fresh=True), "PERSON", True, True),
        (Caller("token", role=Role.TRADER), "SYSTEM", False, False),
        (Caller("anonymous"), "SYSTEM", False, False),
        (Caller(), "SYSTEM", False, False),
        (Caller("session", role=Role.ADMIN, fresh=True, conversation="c1"), "AGENT", False, False),
        (Caller("token", conversation="c1"), "AGENT", False, False),
    ],
)
def test_who_a_caller_is_to_the_core(who: Caller, kind: str, admin: bool, fresh: bool) -> None:
    actor = who.as_actor
    assert (actor.kind, actor.id) == (kind, who.actor)
    assert (actor.admin, actor.fresh_login) == (admin, fresh)


# --- other --------------------------------------------------------------------------------------


async def test_a_known_login_can_read_prices_while_the_database_is_down(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        await log_in(client)
        await client.get(ACCOUNT)
        with database_down(client.services):
            assert (await client.get("/api/v1/market/overview")).status_code == 200
            assert (await client.post(ORDERS, json=ORDER, headers=OWN)).status_code == 503
            client.cookies.clear()
            stranger = {"Cookie": "harness_session=guess"}
            reply = await client.get("/api/v1/market/overview", headers=stranger)
            assert reply.status_code == 503


async def test_websockets_are_closed(client: Client) -> None:
    sent: list[Any] = []

    async def receive() -> Any:
        return {"type": "websocket.connect"}

    async def send(message: Any) -> None:
        sent.append(message)

    scope = {"type": "websocket", "path": "/api/v1/x", "headers": [], "query_string": b""}
    await client._transport.app(scope, receive, send)  # type: ignore[attr-defined]
    assert sent == [{"type": "websocket.close", "code": 1008}]


async def test_chat_and_backtests_have_a_limit_per_client(connect: Connect) -> None:
    async with connect(allow_open_api=True, chat_per_minute=2, backtests_per_minute=1) as client:
        await client.ask("/help")
        await client.ask("/help")
        reply = await client.post("/api/v1/chat", json={"message": "/help"})
        assert reply.status_code == 429 and reply.headers["retry-after"] == "60"
        other = client_for(client, address="10.0.0.9")
        events = await other.ask("/backtest momentum")
        assert events[-1][0] == "done"
        again = await other.post("/api/v1/research/backtests", json={})
        assert (again.status_code, again.json()["error"]["code"]) == (429, "too_many_requests")


async def test_a_sub_path_does_not_skip_the_login(connect: Connect) -> None:
    """``uvicorn --root-path`` puts the prefix in front of every path the app sees."""
    async with connect(harness_password=PASSWORD) as client:
        app = client._transport.app  # type: ignore[attr-defined]
        transport = httpx.ASGITransport(app, root_path="/trading")
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as behind:
            assert (await behind.get("/trading" + ACCOUNT)).status_code == 401
            halt = {"engaged": True, "reason": "x"}
            reply = await behind.post("/trading/api/v1/paper/kill-switch", json=halt)
            assert reply.status_code == 401
            assert (await behind.get("/trading" + SESSION)).status_code == 200
