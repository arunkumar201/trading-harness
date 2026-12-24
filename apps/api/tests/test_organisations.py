"""Two customers on one installation: neither one finds, changes or guesses anything of the other's.

Most of these run on SQLite, where the filter in our own code does the work alone. The app refuses
a second organisation there, so the tests put one in by hand. ``test_isolation.py`` shows what
PostgreSQL adds.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from api_support import Client, Connect, client_for
from harness_api.context import FIRST_ORGANISATION, Caller, Role, acting_as
from harness_api.db import Base, OrganisationRow
from harness_api.tenancy import OPENS, SHARED, Tenant
from sqlalchemy import insert, update

PASSWORD = "correct horse battery"
OTHER_PASSWORD = "another horse battery"
OWN = {"Origin": "http://localhost"}
BETA = "b" * 32
SETTINGS: dict[str, Any] = {
    "harness_password": PASSWORD,
    "research_in_api": False,
    "chat_per_minute": 100,
    "backtests_per_minute": 100,
    "login_attempts_per_client": 100,
}


async def sign_in(
    client: Client, name: str | None, password: str = PASSWORD, organisation: str | None = None
) -> int:
    given = {"name": name, "organisation": organisation}
    body = {"password": password} | {k: v for k, v in given.items() if v is not None}
    return (await client.post("/api/v1/session", json=body, headers=OWN)).status_code


async def add_beta(client: Client) -> None:
    sessions = client.services.sessions
    async with sessions.begin() as session:
        await session.execute(
            insert(OrganisationRow).values(
                id=BETA, slug="beta", name="Beta", created_at=datetime.now(UTC)
            )
        )
    with acting_as(Caller(organisation_id=BETA)):
        await client.services.logins.users.add("asha", Role.ADMIN, OTHER_PASSWORD)


@asynccontextmanager
async def two(connect: Connect, **options: Any) -> AsyncIterator[tuple[Client, Client]]:
    """An admin called asha in each of two organisations. The owner's client is the first's."""
    async with connect(**SETTINGS, **options) as client:
        await client.services.logins.users.add("asha", Role.ADMIN, PASSWORD)
        await add_beta(client)
        first, other = client_for(client), client_for(client)
        assert await sign_in(first, "asha") == 204
        assert await sign_in(other, "asha", OTHER_PASSWORD, "beta") == 204
        for one in (first, other):
            one.headers.update(OWN)
        yield first, other


def test_every_table_is_shared_or_a_customers() -> None:
    """A new table must say which it is, or it could hold a customer's rows with no filter."""
    customers = {
        m.class_.__tablename__ for m in Base.registry.mappers if issubclass(m.class_, Tenant)
    }
    assert customers.isdisjoint(SHARED)
    assert set(Base.metadata.tables) == customers | SHARED
    assert set().union(*OPENS.values()) <= customers


async def test_the_same_name_in_two_organisations(connect: Connect) -> None:
    async with two(connect) as (first, other):
        for client, slug in ((first, "default"), (other, "beta")):
            seen = (await client.get("/api/v1/session")).json()
            assert seen["organisation"]["slug"] == slug
            assert seen["operator"] is False
            users = (await client.get("/api/v1/users")).json()["users"]
            assert [(u["name"], u["sessions"]) for u in users] == [("asha", 1)]


async def test_a_password_only_opens_its_own_organisation(connect: Connect) -> None:
    async with two(connect) as (first, _):
        tries = [
            ("asha", PASSWORD, "beta"),
            ("asha", OTHER_PASSWORD, None),
            ("asha", PASSWORD, "gamma"),
        ]
        for name, password, slug in tries:
            assert await sign_in(client_for(first), name, password, slug) == 401
        # The owner's password belongs to the first organisation alone.
        assert await sign_in(client_for(first), None, PASSWORD, "beta") == 422


async def test_an_admin_manages_only_their_own_people(connect: Connect) -> None:
    async with two(connect) as (first, other):
        person = {"name": "ravi", "role": "trader", "password": PASSWORD, "temporary": False}
        assert (await first.post("/api/v1/users", json=person)).status_code == 201
        users = "/api/v1/users"
        assert (await other.patch(f"{users}/ravi", json={"role": "viewer"})).status_code == 404
        assert (await other.delete(f"{users}/ravi")).status_code == 404
        assert (await other.delete(f"{users}/ravi/sessions")).status_code == 404
        assert (await other.delete(f"{users}/ravi/two-step")).status_code == 404
        # The name is free there, and the last admin is counted there.
        assert (await other.post(users, json=person)).status_code == 201
        assert (await other.delete(f"{users}/asha")).status_code == 409
        names = [u["name"] for u in (await first.get(users)).json()["users"]]
        assert names == ["asha", "ravi"]


async def test_too_many_tries_at_one_customer_leave_the_other_alone(connect: Connect) -> None:
    async with two(connect, login_attempts_total=3) as (first, _):
        for _ in range(3):
            assert await sign_in(client_for(first), "nobody", "wrong password", "beta") == 401
        assert await sign_in(client_for(first), "asha", OTHER_PASSWORD, "beta") == 429
        assert await sign_in(client_for(first), "asha") == 204


async def test_a_suspended_organisation_is_shut(connect: Connect) -> None:
    async with two(connect) as (first, other):
        async with first.services.sessions.begin() as session:
            await session.execute(
                update(OrganisationRow)
                .where(OrganisationRow.id == BETA)
                .values(suspended_at=datetime.now(UTC))
            )
        assert (await other.get("/api/v1/users")).status_code == 401
        assert await sign_in(client_for(first), "asha", OTHER_PASSWORD, "beta") == 403
        # A stranger with a wrong password learns nothing about it.
        assert await sign_in(client_for(first), "asha", "wrong password", "beta") == 401
        assert (await first.get("/api/v1/users")).status_code == 200


@pytest.mark.parametrize("caller", [Caller(), Caller("token"), Caller("local")])
def test_a_caller_without_an_organisation_is_the_first_ones(caller: Caller) -> None:
    assert caller.organisation_id == FIRST_ORGANISATION
