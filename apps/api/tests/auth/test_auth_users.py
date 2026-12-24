"""People with a login of their own, and the command that makes the first admin."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest
from api_support import Client, Connect, client_for, database_down
from harness_api.auth import __main__ as command
from harness_api.auth.users import Users
from harness_api.context import Role
from harness_api.db import AuditRow, LoginSessionRow, UserRow, create_engine, create_sessions
from harness_api.http import ApiError
from harness_api.settings import Settings
from sqlalchemy import delete, select

PASSWORD = "correct horse battery"
OTHER = "another long password"
OWN = {"Origin": "http://localhost"}
USERS = "/api/v1/users"
ACCOUNT = "/api/v1/paper/account"


async def sign_in(client: Client, name: str, password: str = PASSWORD) -> int:
    body = {"name": name, "password": password}
    return (await client.post("/api/v1/session", json=body, headers=OWN)).status_code


async def add(client: Client, name: str, role: str) -> Any:
    person = {"name": name, "role": role, "password": PASSWORD, "temporary": False}
    return await client.post(USERS, json=person, headers=OWN)


async def test_the_password_is_kept_as_argon2id(client: Client) -> None:
    assert (await add(client, "  Asha ", "admin")).json()["name"] == "asha"
    assert await sign_in(client, "ASHA") == 204
    async with client.services.sessions() as session:
        user = (await session.scalars(select(UserRow))).one()
    assert user.password_hash.startswith("$argon2id$v=19$m=65536,t=3,p=4$")
    assert PASSWORD not in user.password_hash


async def test_with_a_user_this_machine_must_sign_in_too(client: Client) -> None:
    """No password is set, so until now every request from here was let in."""
    assert (await client.get(ACCOUNT)).status_code == 200
    assert (await add(client, "asha", "admin")).status_code == 201
    assert (await client.get(ACCOUNT)).status_code == 401
    assert (await client.get("/api/v1/session")).json()["required"] is True
    nameless = await client.post("/api/v1/session", json={"password": PASSWORD})
    assert nameless.status_code == 409 and "your name" in nameless.json()["error"]["message"]
    assert await sign_in(client, "asha") == 204
    assert (await client.get(ACCOUNT)).status_code == 200


async def test_a_user_made_by_the_command_counts_soon(
    connect: Connect, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("harness_api.auth.users._LOOK_EVERY", 0.0)
    async with connect() as client:
        assert (await client.get(ACCOUNT)).status_code == 200
        await command.create_admin(Settings(database_url=database_url), "asha", PASSWORD)
        assert (await client.get(ACCOUNT)).status_code == 401
        # It stays that way when the database is gone.
        with database_down(client.services):
            assert (await client.get("/api/v1/market/overview")).status_code == 401


async def test_a_wrong_name_and_a_wrong_password_look_the_same(client: Client) -> None:
    await add(client, "asha", "admin")
    replies = []
    for name in ("asha", "nobody"):
        body = {"name": name, "password": OTHER}
        started = time.perf_counter()
        reply = await client.post("/api/v1/session", json=body)
        replies.append((reply.status_code, reply.json(), time.perf_counter() - started > 0.02))
    assert replies[0] == replies[1]
    assert replies[0][0] == 401 and replies[0][2]


async def test_signing_in_gives_no_new_guesses(client: Client) -> None:
    await add(client, "asha", "admin")
    assert await sign_in(client, "asha") == 204
    await add(client, "ravi", "viewer")
    ravi = client_for(client)
    guesses = []
    for _ in range(3):
        guesses += [await sign_in(ravi, "asha", OTHER) for _ in range(2)]
        await sign_in(ravi, "ravi")
    # The sixth wrong guess from one address is refused, however often ravi signed in between.
    assert guesses == [401] * 5 + [429]


async def test_changes_count_at_once(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        await client.post("/api/v1/session", json={"password": PASSWORD}, headers=OWN)
        await add(client, "asha", "admin")
        await add(client, "ravi", "trader")
        ravi = client_for(client)
        assert await sign_in(ravi, "ravi") == 204
        halt = {"state": "HALTED", "reason": "Stop"}
        path = "/api/v1/paper/trading-state"
        assert (await ravi.post(path, json=halt, headers=OWN)).status_code == 200

        change = await client.patch(f"{USERS}/ravi", json={"role": "viewer"}, headers=OWN)
        assert change.json()["role"] == "viewer"
        assert (await ravi.post(path, json=halt, headers=OWN)).status_code == 403
        assert (await ravi.get(ACCOUNT)).status_code == 200

        await client.patch(
            f"{USERS}/ravi", json={"password": OTHER, "temporary": False}, headers=OWN
        )
        assert (await ravi.get(ACCOUNT)).status_code == 401  # signed out
        assert await sign_in(ravi, "ravi") == 401
        assert await sign_in(ravi, "ravi", OTHER) == 204

        assert (await client.delete(f"{USERS}/ravi", headers=OWN)).status_code == 204
        with database_down(client.services):  # not even from memory
            assert (await ravi.get("/api/v1/market/overview")).status_code == 503
        assert (await ravi.get(ACCOUNT)).status_code == 401
        assert await sign_in(ravi, "ravi", OTHER) == 401
        assert [u["name"] for u in (await client.get(USERS)).json()["users"]] == ["asha"]
        async with client.services.sessions() as session:
            log = (await session.scalars(select(AuditRow).order_by(AuditRow.seq))).all()
        assert [r.action for r in log if r.action.startswith("user.")] == [
            *("user.add", "user.add", "user.change", "user.change", "user.remove")
        ]


async def test_a_session_without_its_user_is_nobodys(client: Client) -> None:
    """It must never fall back to the owner's rights."""
    await add(client, "asha", "admin")
    await sign_in(client, "asha")
    async with client.services.sessions.begin() as session:
        await session.execute(delete(UserRow))
    assert (await client.get(ACCOUNT)).status_code == 401
    async with client.services.sessions() as session:
        assert (await session.scalars(select(LoginSessionRow))).one().user_id is not None


async def test_there_is_always_an_admin(client: Client) -> None:
    first = await add(client, "ravi", "trader")
    assert first.status_code == 409 and "first user" in first.json()["error"]["message"]
    assert (await client.get(ACCOUNT)).status_code == 200  # nobody is locked out
    await add(client, "asha", "admin")
    await sign_in(client, "asha")
    assert (await add(client, "Asha", "admin")).status_code == 409  # the name is taken
    demote = await client.patch(f"{USERS}/asha", json={"role": "viewer"}, headers=OWN)
    assert demote.status_code == 409
    assert (await client.delete(f"{USERS}/asha", headers=OWN)).status_code == 409
    assert (await client.get("/api/v1/session")).json()["role"] == "admin"
    assert (await client.delete(f"{USERS}/nobody", headers=OWN)).status_code == 404


async def test_two_admins_cannot_demote_each_other(client: Client) -> None:
    await add(client, "asha", "admin")
    users = client.services.logins.users
    await users.add("ravi", Role.ADMIN, PASSWORD)
    outcomes = await asyncio.gather(
        *(users.change(name, role=Role.VIEWER, password=None) for name in ("asha", "ravi")),
        return_exceptions=True,
    )
    assert sum(isinstance(o, ApiError) for o in outcomes) == 1
    assert sorted(u.role for u in await users.all()) == ["admin", "viewer"]


@pytest.mark.parametrize(
    "person",
    [
        {"name": "asha", "role": "admin", "password": "short"},
        {"name": "asha", "role": "owner", "password": PASSWORD},
        {"name": "a:b", "role": "admin", "password": PASSWORD},
        {"name": "", "role": "admin", "password": PASSWORD},
        {"name": "a" * 33, "role": "admin", "password": PASSWORD},
    ],
)
async def test_bad_users_are_refused(client: Client, person: dict[str, str]) -> None:
    assert (await client.post(USERS, json=person)).status_code == 422


# --- python -m harness_api.auth create-admin ---------------------------------------------------


def run_command(monkeypatch: pytest.MonkeyPatch, name: str, *passwords: str) -> int:
    typed = iter(passwords)
    monkeypatch.setattr("sys.argv", ["auth", "create-admin"])
    monkeypatch.setattr("builtins.input", lambda _: name)
    monkeypatch.setattr("getpass.getpass", lambda _: next(typed))
    return command.main()


def test_create_admin(
    database_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", database_url)
    assert run_command(monkeypatch, "asha", PASSWORD, OTHER) == 1
    assert run_command(monkeypatch, "asha", "short", "short") == 1
    assert "at least 12" in capsys.readouterr().out
    assert run_command(monkeypatch, "Asha", PASSWORD, PASSWORD) == 0
    assert run_command(monkeypatch, "asha", PASSWORD, PASSWORD) == 1
    said = capsys.readouterr()
    assert "asha can sign in" in said.out and "already" in said.out
    assert PASSWORD not in said.out + said.err

    async def look() -> list[tuple[str, str]]:
        engine = create_engine(database_url)
        try:
            return [(u.name, u.role) for u in await Users(create_sessions(engine), None).all()]  # type: ignore[arg-type]
        finally:
            await engine.dispose()

    assert asyncio.run(look()) == [("asha", "admin")]
