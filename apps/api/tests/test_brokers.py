"""Connecting a broker of your own: the login, its daily end, and whose it is."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from api_support import Connect, client_for
from auth.test_auth_roles import PASSWORD, code, make_logins_old, people, sign_in
from harness.brokers import next_login_end
from harness_api.auth import two_step
from harness_api.db import BrokerConnectionRow
from sqlalchemy import select

BROKERS = "/api/v1/brokers"
PRACTICE = f"{BROKERS}/practice"


async def age(client: Any, table: Any, column: str, by: timedelta) -> None:
    """Time passes, for the rows' own ends."""
    async with client.services.sessions.begin() as session:
        for row in await session.scalars(select(table)):
            setattr(row, column, getattr(row, column) - by)


def states(reply: Any) -> dict[str, str]:
    assert reply.status_code == 200, reply.text
    return {broker["id"]: broker["state"] for broker in reply.json()["brokers"]}


async def link(client: Any, broker: str = "practice") -> None:
    started = await client.post(f"{BROKERS}/{broker}/connect")
    assert started.status_code == 200, started.text
    body = {"state": started.json()["state"], "code": "practice"}
    assert (await client.post(f"{BROKERS}/{broker}/callback", json=body)).status_code == 200


def test_a_broker_login_ends_at_six_in_the_morning_in_india() -> None:
    assert next_login_end(datetime(2026, 12, 24, 0, 29, tzinfo=UTC)) == datetime(
        2026, 12, 24, 0, 30, tzinfo=UTC
    )
    assert next_login_end(datetime(2026, 12, 24, 0, 30, tzinfo=UTC)) == datetime(
        2026, 12, 25, 0, 30, tzinfo=UTC
    )


async def test_connect_read_and_disconnect(connect: Connect) -> None:
    async with connect() as client:
        assert set(states(await client.get(BROKERS)).values()) == {"not_connected"}
        assert code(await client.get(f"{PRACTICE}/portfolio")) == (409, "conflict")

        await link(client)
        assert states(await client.get(BROKERS))["practice"] == "connected"
        portfolio = (await client.get(f"{PRACTICE}/portfolio")).json()
        assert len(portfolio["holdings"]) == 5
        assert {h["currency"] for h in portfolio["holdings"]} == {"INR"}

        async with client.services.sessions() as session:
            row = await session.scalar(select(BrokerConnectionRow))
        assert row is not None and row.sealed is not None
        assert "practice-" not in row.sealed  # the token is stored encrypted

        assert states(await client.delete(PRACTICE))["practice"] == "not_connected"
        assert code(await client.delete(PRACTICE)) == (404, "not_found")


async def test_other_markets_keep_their_own_currencies(connect: Connect) -> None:
    async with connect() as client:
        await link(client, "practice-global")
        await link(client, "practice-currency")
        abroad = (await client.get(f"{BROKERS}/practice-global/portfolio")).json()
        assert {h["currency"] for h in abroad["holdings"]} == {"USD"}
        currency = (await client.get(f"{BROKERS}/practice-currency/portfolio")).json()
        short = next(h for h in currency["holdings"] if h["symbol"] == "EURINR")
        assert (short["quantity"], short["multiplier"], short["profit"]) == ("-1", 1000, "450.00")
        assert {cash["currency"] for cash in currency["cash"]} == {"INR", "USD"}

        held = await client.post("/api/v1/tools/get_broker_holdings", json={"arguments": {}})
        assert held.status_code == 200, held.text
        assert held.json()["synthetic"] is True
        assert len(held.json()["data"]["accounts"]) == 2


async def test_a_login_works_once_and_not_after_ten_minutes(connect: Connect) -> None:
    async with connect() as client:
        state = (await client.post(f"{PRACTICE}/connect")).json()["state"]
        body = {"state": state, "code": "practice"}
        wrong = {"state": "somebody-elses", "code": "practice"}
        assert code(await client.post(f"{PRACTICE}/callback", json=wrong)) == (409, "conflict")
        assert (await client.post(f"{PRACTICE}/callback", json=body)).status_code == 200
        assert code(await client.post(f"{PRACTICE}/callback", json=body)) == (409, "conflict")

        late = (await client.post(f"{PRACTICE}/connect")).json()["state"]
        await age(client, BrokerConnectionRow, "state_until", timedelta(minutes=11))
        body = {"state": late, "code": "practice"}
        assert code(await client.post(f"{PRACTICE}/callback", json=body)) == (409, "conflict")


async def test_the_next_morning_asks_for_a_new_login(connect: Connect) -> None:
    async with connect() as client:
        await link(client)
        await age(client, BrokerConnectionRow, "expires_at", timedelta(days=1))
        assert states(await client.get(BROKERS))["practice"] == "login_needed"
        assert code(await client.get(f"{PRACTICE}/portfolio")) == (409, "conflict")
        await link(client)
        assert states(await client.get(BROKERS))["practice"] == "connected"


async def test_a_connection_is_one_persons_own(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        three = await people(client)
        await link(three["trader"])
        assert states(await three["admin"].get(BROKERS))["practice"] == "not_connected"
        assert code(await three["admin"].get(f"{PRACTICE}/portfolio")) == (409, "conflict")
        assert code(await three["viewer"].post(f"{PRACTICE}/connect")) == (403, "forbidden")

        await make_logins_old(client)
        assert code(await three["trader"].post(f"{PRACTICE}/connect")) == (
            403,
            "fresh_login_required",
        )


async def test_a_script_can_not_connect(connect: Connect) -> None:
    token = "a-script-token-of-some-length"
    async with connect(harness_api_token=token) as client:
        client.headers["Authorization"] = f"Bearer {token}"
        assert code(await client.post(f"{PRACTICE}/connect")) == (403, "forbidden")


async def test_removing_a_person_removes_their_connection(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        three = await people(client)
        await link(three["trader"])
        owner = client
        assert (await owner.delete("/api/v1/users/a-trader")).status_code in (200, 204)
        async with client.services.sessions() as session:
            assert await session.scalar(select(BrokerConnectionRow)) is None


@pytest.mark.parametrize("way", ["password", "link", "two_step"])
async def test_a_way_in_from_somebody_else_ends_the_connections(connect: Connect, way: str) -> None:
    async with connect(harness_password=PASSWORD) as client:
        three = await people(client)
        await link(three["trader"])
        await link(three["admin"])
        user, chosen = "/api/v1/users/a-trader", "chosen by the admin 1"
        if way == "password":
            new = {"password": chosen, "temporary": False}
            assert (await three["admin"].patch(user, json=new)).status_code == 200
        elif way == "link":
            secret = (await three["admin"].post(f"{user}/link")).json()["secret"]
            joined = await client.post(
                "/api/v1/join", json={"secret": secret, "name": None, "password": chosen}
            )
            assert joined.status_code == 200, joined.text
        else:
            chosen = PASSWORD
            assert (await three["admin"].delete(f"{user}/two-step")).status_code == 200
        as_trader = await sign_in(client_for(client), "a-trader", chosen)
        assert states(await as_trader.get(BROKERS))["practice"] == "not_connected"
        assert code(await as_trader.get(f"{PRACTICE}/portfolio")) == (409, "conflict")
        assert states(await three["admin"].get(BROKERS))["practice"] == "connected"


async def test_changing_your_own_login_keeps_your_connections(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        three = await people(client)
        admin = three["admin"]
        await link(admin)
        new = {"current": PASSWORD, "new": "quite another long password"}
        assert (await admin.post("/api/v1/account/password", json=new)).status_code == 204
        assert states(await admin.get(BROKERS))["practice"] == "connected"

        secret = (await admin.post("/api/v1/account/two-step")).json()["secret"]
        right = {"code": two_step.code_at(secret, int(time.time()) // 30)}
        assert (await admin.post("/api/v1/account/two-step/confirm", json=right)).status_code == 200
        assert (await admin.delete("/api/v1/account/two-step")).status_code == 204
        assert states(await admin.get(BROKERS))["practice"] == "connected"

        # The same from the list of users.
        own = {"password": "a third long password", "temporary": False}
        assert (await admin.patch("/api/v1/users/a-admin", json=own)).status_code == 200
        again = await sign_in(client_for(client), "a-admin", own["password"])
        assert states(await again.get(BROKERS))["practice"] == "connected"
        assert (
            await again.patch("/api/v1/users/a-admin", json={"role": "admin"})
        ).status_code == 200
        assert states(await again.get(BROKERS))["practice"] == "connected"
