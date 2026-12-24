"""A company's own rule on who must use two-step sign-in, beside the one of the server."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from api_support import Client, Connect, client_for
from harness_api.auth import two_step
from harness_api.context import Role
from harness_api.db import AuditRow, LoginSessionRow, OrganisationRow
from sqlalchemy import select, update
from test_organisations import BETA, OTHER_PASSWORD, OWN, PASSWORD, sign_in, two

RULE = "/api/v1/two-step-rule"
SESSION = "/api/v1/session"
MINE = "/api/v1/account"
USERS = "/api/v1/users"
DATA = "/api/v1/paper/account"


class Clock:
    """Moves the authenticator app and the server on together, since a code works only once."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.now = time.time()
        monkeypatch.setattr(two_step.time, "time", lambda: self.now)

    def code(self, secret: str) -> str:
        self.now += 60
        return two_step.code_at(secret, int(self.now) // 30)


def code(reply: httpx.Response) -> tuple[int, str]:
    return reply.status_code, reply.json()["error"]["code"]


async def turn_on(client: Client, clock: Clock) -> None:
    setup = (await client.post(f"{MINE}/two-step")).json()
    proof = {"code": clock.code(setup["secret"])}
    reply = await client.post(f"{MINE}/two-step/confirm", json=proof)
    assert reply.status_code == 200, reply.text


async def make_logins_old(client: Client) -> None:
    async with client.services.sessions.begin() as session:
        old = datetime.now(UTC) - timedelta(minutes=6)
        await session.execute(update(LoginSessionRow).values(created_at=old))


async def actions(client: Client) -> list[str]:
    async with client.services.sessions() as session:
        return list(await session.scalars(select(AuditRow.action)))


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    return Clock(monkeypatch)


async def ask(client: Client, rule: str) -> Any:
    return await client.put(RULE, json={"company": rule})


async def colleague(admin: Client, name: str, role: str, organisation: str | None = None) -> Client:
    """Somebody the admin adds, signed in on a computer of their own."""
    asked = {"name": name, "role": role, "password": PASSWORD, "temporary": False}
    assert (await admin.post(USERS, json=asked)).status_code == 201
    theirs = client_for(admin)
    theirs.headers.update(OWN)
    assert await sign_in(theirs, name, PASSWORD, organisation) == 204
    return theirs


async def next_step(client: Client) -> tuple[str | None, str | None]:
    now = (await client.get(SESSION)).json()
    return now["role"], now["next"]


async def test_it_starts_as_the_server_has_it(connect: Connect) -> None:
    async with two(connect) as (admin, _):
        assert (await admin.get(RULE)).json() == {"server": "nobody", "company": "nobody"}
        assert (await admin.get(DATA)).status_code == 200


@pytest.mark.parametrize(
    ("rule", "stopped"),
    [("nobody", set()), ("admins", {"admin"}), ("everyone", {"admin", "trader", "viewer"})],
)
async def test_each_choice_counts_at_once_for_whom_it_names(
    connect: Connect, clock: Clock, rule: str, stopped: set[str]
) -> None:
    async with two(connect) as (admin, _):
        people = {role: await colleague(admin, f"a-{role}", role) for role in Role}
        await turn_on(admin, clock)
        reply = await ask(admin, rule)
        assert (reply.status_code, reply.json()) == (200, {"server": "nobody", "company": rule})
        assert (await admin.get(DATA)).status_code == 200  # whoever turned it on goes on
        for role, person in people.items():  # they were signed in already
            assert (await person.get(DATA)).status_code == (403 if role in stopped else 200)
            asked = (None, "set_up_two_step") if role in stopped else (role, None)
            assert await next_step(person) == asked
            assert (await person.get(MINE)).json()["two_step_required"] is (role in stopped)
        for role in stopped:
            await turn_on(people[role], clock)
            assert await next_step(people[role]) == (role, None)
            assert (await people[role].get(DATA)).status_code == 200


async def test_until_it_is_set_up_nothing_else_answers(connect: Connect, clock: Clock) -> None:
    async with two(connect) as (admin, _):
        ravi = await colleague(admin, "ravi", "trader")
        await turn_on(admin, clock)
        await ask(admin, "everyone")
        others: list[tuple[str, str, Any]] = [
            ("GET", f"{MINE}/sessions", None),
            ("DELETE", f"{MINE}/sessions", None),
            ("DELETE", f"{MINE}/sessions/{'a' * 16}", None),
            ("POST", f"{MINE}/password", {"current": PASSWORD, "new": OTHER_PASSWORD}),
            ("POST", f"{MINE}/export", {}),
            ("POST", f"{MINE}/close", {"name": "ravi"}),
            ("POST", f"{MINE}/recovery-codes", None),
            ("DELETE", f"{MINE}/two-step", None),
            ("GET", "/api/v1/status", None),
            ("GET", "/api/v1/audit", None),
        ]
        for method, path, body in others:
            reply = await ravi.request(method, path, json=body)
            assert code(reply) == (403, "step_required"), path
        # Signing in again asks for the same, and signing out works.
        assert await sign_in(ravi, "ravi") == 204
        assert await next_step(ravi) == (None, "set_up_two_step")
        assert (await ravi.delete(SESSION)).status_code == 204


async def test_the_rule_of_one_company_changes_nothing_for_another(
    connect: Connect, clock: Clock
) -> None:
    async with two(connect) as (admin, other):
        ravi = await colleague(other, "ravi", "viewer", "beta")
        await turn_on(admin, clock)
        assert (await ask(admin, "everyone")).status_code == 200
        assert (await other.get(RULE)).json() == {"server": "nobody", "company": "nobody"}
        for person in (other, ravi):
            assert (await person.get(DATA)).status_code == 200
            assert (await person.get(MINE)).json()["two_step_required"] is False
        # And the other way round, with a rule of their own.
        await turn_on(other, clock)
        assert (await ask(other, "admins")).status_code == 200
        assert (await admin.get(RULE)).json()["company"] == "everyone"
        assert (await ravi.get(DATA)).status_code == 200
        assert "company.two_step" in [
            row["action"] for row in (await other.get("/api/v1/audit")).json()["entries"]
        ]


@pytest.mark.parametrize(
    ("server", "refused"), [("admins", ["nobody"]), ("everyone", ["nobody", "admins"])]
)
async def test_a_company_cant_go_below_the_server(
    connect: Connect, clock: Clock, server: str, refused: list[str]
) -> None:
    async with two(connect, two_step_required=server) as (admin, _):
        assert await next_step(admin) == (None, "set_up_two_step")
        assert code(await admin.get(RULE)) == (403, "step_required")
        await turn_on(admin, clock)
        for rule in refused:
            assert code(await ask(admin, rule)) == (409, "conflict")
        assert (await admin.get(RULE)).json() == {"server": server, "company": "nobody"}
        asha = await colleague(admin, "meera", "admin")
        assert await next_step(asha) == (None, "set_up_two_step")
        assert (await ask(admin, "everyone")).status_code == 200


async def test_the_stricter_of_the_two_counts(connect: Connect, clock: Clock) -> None:
    async with two(connect, two_step_required="admins") as (admin, _):
        await turn_on(admin, clock)
        ravi = await colleague(admin, "ravi", "viewer")
        assert (await ravi.get(DATA)).status_code == 200
        await ask(admin, "everyone")
        assert await next_step(ravi) == (None, "set_up_two_step")
        await ask(admin, "admins")
        assert await next_step(ravi) == ("viewer", None)


async def test_whoever_turns_it_on_must_have_it(connect: Connect, clock: Clock) -> None:
    async with two(connect) as (admin, _):
        for rule in ("admins", "everyone"):
            assert code(await ask(admin, rule)) == (409, "conflict")
        assert (await admin.get(DATA)).status_code == 200
        await admin.post(f"{MINE}/two-step")  # begun, and not proved with a code
        assert code(await ask(admin, "admins")) == (409, "conflict")
        # The owner's password has no second step, so it can't turn the rule on, only down.
        owner = client_for(admin)
        owner.headers.update(OWN)
        assert await sign_in(owner, None) == 204
        assert code(await ask(owner, "admins")) == (409, "conflict")
        await turn_on(admin, clock)
        assert (await ask(admin, "everyone")).status_code == 200
        assert (await owner.get(DATA)).status_code == 200
        assert (await ask(owner, "nobody")).status_code == 200


async def test_an_admin_with_a_lost_phone_gets_back_in(connect: Connect, clock: Clock) -> None:
    async with two(connect) as (admin, _):
        meera = await colleague(admin, "meera", "admin")
        for person in (admin, meera):
            await turn_on(person, clock)
        await ask(admin, "everyone")
        assert (await admin.delete(f"{USERS}/meera/two-step")).status_code == 200
        assert await sign_in(meera, "meera") == 204
        assert await next_step(meera) == (None, "set_up_two_step")
        await turn_on(meera, clock)
        assert await next_step(meera) == ("admin", None)


async def test_moving_to_another_phone_leaves_only_the_setup(
    connect: Connect, clock: Clock
) -> None:
    async with two(connect) as (admin, _):
        await turn_on(admin, clock)
        await ask(admin, "admins")
        assert (await admin.delete(f"{MINE}/two-step")).status_code == 204
        assert code(await admin.get(DATA)) == (403, "step_required")
        await turn_on(admin, clock)
        assert (await admin.get(DATA)).status_code == 200


async def test_an_old_sign_in_proves_itself_again_before_the_setup(
    connect: Connect, clock: Clock
) -> None:
    async with two(connect) as (admin, _):
        ravi = await colleague(admin, "ravi", "viewer")
        await turn_on(admin, clock)
        await ask(admin, "everyone")
        await make_logins_old(ravi)
        assert code(await ravi.post(f"{MINE}/two-step")) == (403, "fresh_login_required")
        assert await sign_in(ravi, "ravi") == 204
        await turn_on(ravi, clock)
        assert (await ravi.get(DATA)).status_code == 200


async def test_who_may_see_and_change_it(connect: Connect, clock: Clock) -> None:
    async with two(connect) as (admin, _):
        await turn_on(admin, clock)
        for role in ("trader", "viewer"):
            person = await colleague(admin, f"a-{role}", role)
            assert code(await person.get(RULE)) == (403, "forbidden")
            assert code(await ask(person, "nobody")) == (403, "forbidden")
        assert code(await ask(admin, "some")) == (422, "invalid_request")
        extra = {"company": "admins", "organisation": "beta"}
        assert code(await admin.put(RULE, json=extra)) == (422, "invalid_request")
        await make_logins_old(admin)
        assert code(await ask(admin, "admins")) == (403, "fresh_login_required")
        assert "company.two_step" not in await actions(admin)


async def test_an_unchanged_rule_is_not_logged(connect: Connect, clock: Clock) -> None:
    async with two(connect) as (admin, _):
        await turn_on(admin, clock)
        for _again in range(2):
            assert (await ask(admin, "admins")).status_code == 200
        assert (await actions(admin)).count("company.two_step") == 1


async def test_a_new_organisation_starts_without_a_rule(connect: Connect) -> None:
    async with two(connect) as (admin, _), admin.services.sessions() as session:
        found = select(OrganisationRow.two_step_required).where(OrganisationRow.id == BETA)
        assert await session.scalar(found) == "nobody"
