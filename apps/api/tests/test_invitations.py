"""Links that let one person in: they work once, for a while, and for one organisation."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from api_support import Client, Connect, client_for
from harness_api.context import Role
from harness_api.db import InvitationRow
from sqlalchemy import text, update
from test_organisations import BETA, OTHER_PASSWORD, PASSWORD, sign_in, two

LINKS = "/api/v1/invitations"
JOIN = "/api/v1/join"


async def link(client: Client, role: str = "trader") -> dict[str, Any]:
    made = await client.post(LINKS, json={"role": role})
    assert made.status_code == 201, made.text
    return made.json()


async def join(client: Client, secret: str, name: str | None = "ravi") -> int:
    body = {"secret": secret, "password": PASSWORD} | ({"name": name} if name else {})
    return (await client_for(client).post(JOIN, json=body)).status_code


async def test_a_link_works_once_and_for_its_organisation(connect: Connect) -> None:
    async with two(connect) as (first, other):
        secret = (await link(other))["secret"]
        offer = await client_for(first).post(f"{JOIN}/look", json={"secret": secret})
        assert offer.json() == {
            "organisation": {"slug": "beta", "name": "Beta"},
            "role": "trader",
            "user": None,
        }
        assert await join(first, secret) == 200
        assert await join(first, secret, "mira") == 404
        assert await sign_in(client_for(first), "ravi", PASSWORD, "beta") == 204
        assert await sign_in(client_for(first), "ravi") == 401
        names = [u["name"] for u in (await first.get("/api/v1/users")).json()["users"]]
        assert names == ["asha"]


async def test_a_link_runs_out_and_can_be_withdrawn(connect: Connect) -> None:
    async with two(connect) as (first, other):
        old, withdrawn = await link(first), await link(first)
        assert (await other.get(LINKS)).json()["invitations"] == []
        assert (await other.delete(f"{LINKS}/{withdrawn['id']}")).status_code == 404
        assert (await first.delete(f"{LINKS}/{withdrawn['id']}")).status_code == 204
        async with first.services.sessions.begin() as session:
            await session.execute(
                update(InvitationRow)
                .where(InvitationRow.id == old["id"])
                .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
            )
        assert [await join(first, one["secret"]) for one in (old, withdrawn)] == [404, 404]
        assert (await first.get(LINKS)).json()["invitations"] == []


async def test_a_name_that_is_taken_leaves_the_link_working(connect: Connect) -> None:
    async with two(connect) as (first, _):
        secret = (await link(first))["secret"]
        assert await join(first, secret, "asha") == 409
        assert await join(first, secret, "ravi") == 200


async def test_a_link_for_a_new_password(connect: Connect) -> None:
    async with two(connect) as (first, other):
        await first.services.logins.users.add("ravi", Role.TRADER, OTHER_PASSWORD)
        assert (await other.post("/api/v1/users/ravi/link")).status_code == 404
        earlier, newest = [
            (await first.post("/api/v1/users/ravi/link")).json()["secret"] for _ in range(2)
        ]
        ravi = client_for(first)
        assert await sign_in(ravi, "ravi", OTHER_PASSWORD) == 204  # until another one is chosen
        assert await join(first, earlier, None) == 404
        assert await join(first, newest, None) == 200
        assert (await ravi.get("/api/v1/paper/account")).status_code == 401  # signed out
        assert await sign_in(ravi, "ravi", OTHER_PASSWORD) == 401
        assert await sign_in(ravi, "ravi") == 204


async def test_guessing_a_link_is_limited(connect: Connect) -> None:
    async with two(connect, login_attempts_total=3) as (first, _):
        tries = [await join(first, "x" * 40) for _ in range(4)]
        assert tries == [404, 404, 404, 429]


async def test_the_secret_is_kept_nowhere(
    connect: Connect, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(logging.DEBUG)
    async with two(connect) as (first, _):
        secret = (await link(first))["secret"]
        assert await join(first, secret) == 200
        async with first.services.engine.connect() as connection:
            for table in ("invitations", "audit_log"):
                rows = await connection.execute(text(f"SELECT * FROM {table}"))  # noqa: S608
                assert secret not in str(rows.all())
        shown = capsys.readouterr()
        assert secret not in shown.out + shown.err + caplog.text


async def test_a_suspended_organisation_lets_nobody_in(connect: Connect) -> None:
    async with two(connect) as (first, other):
        secret = (await link(other))["secret"]
        await first.services.organisations.change("beta", suspended=True)
        assert await join(first, secret) == 404
        await first.services.organisations.change("beta", suspended=False)
        assert await join(first, secret) == 200
        assert BETA in await first.services.organisations.active()


async def test_sqlite_holds_one_organisation(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD, more_organisations=True) as client:
        assert await sign_in(client, None) == 204
        client.headers["Origin"] = "http://localhost"
        body = {"slug": "gamma", "name": "Gamma"}
        refused = await client.post("/api/v1/platform/organisations", json=body)
        if client.services.engine.dialect.name == "sqlite":
            assert refused.status_code == 409 and "PostgreSQL" in refused.text


async def test_more_organisations_are_off_until_they_are_allowed(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        assert await sign_in(client, None) == 204
        client.headers["Origin"] = "http://localhost"
        body = {"slug": "gamma", "name": "Gamma"}
        refused = await client.post("/api/v1/platform/organisations", json=body)
        assert refused.status_code == 409 and "MORE_ORGANISATIONS" in refused.text


async def test_an_operator_manages_organisations_and_sees_nothing_inside(connect: Connect) -> None:
    async with two(connect) as (first, other):
        owner = client_for(first)
        assert await sign_in(owner, None) == 204
        owner.headers["Origin"] = "http://localhost"
        path = "/api/v1/platform/organisations"
        found = (await owner.get(path)).json()["organisations"]
        assert [(o["slug"], o["people"]) for o in found] == [("default", 1), ("beta", 1)]
        assert (await first.get(path)).status_code == 403  # an admin, and no operator
        assert (await first.get("/api/v1/platform/activity")).status_code == 403
        made = await owner.post(f"{path}/beta/invitation")
        assert await join(first, made.json()["secret"], "second") == 200
        assert (await owner.patch(f"{path}/beta", json={"suspended": True})).status_code == 200
        assert (await other.get("/api/v1/users")).status_code == 401
        assert (await owner.patch(f"{path}/default", json={"suspended": True})).status_code == 409
        activity = (await owner.get("/api/v1/platform/activity")).json()["entries"]
        assert [e["action"] for e in activity] == ["organisation.change"]
        # Its own view is still that of the first organisation.
        users = (await owner.get("/api/v1/users")).json()["users"]
        assert [u["name"] for u in users] == ["asha"]


async def test_an_operator_needs_a_second_step(connect: Connect) -> None:
    async with two(connect) as (first, _):
        await first.services.logins.users.set_operator("asha", True)
        seen = (await first.get("/api/v1/session")).json()
        assert (seen["next"], seen["operator"]) == ("set_up_two_step", False)
