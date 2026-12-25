"""Where a company is and what it trades: who may change it, and to what."""

from __future__ import annotations

import json
from typing import Any

import pytest
from api_support import Client, Connect
from auth.test_auth_roles import code, make_logins_old, people, sign_in
from harness_api import organisations
from harness_api.db import AuditRow, create_engine, migrate
from sqlalchemy import select, text
from test_organisations import SETTINGS, two

PATH = "/api/v1/company-settings"
INDIA = {
    "country": "IN",
    "home_market": "NSE",
    "currency": "INR",
    "time_zone": "Asia/Kolkata",
}
AMERICA = {
    "country": "US",
    "home_market": "NYSE",
    "currency": "USD",
    "time_zone": "America/New_York",
}


def answers(reply: Any) -> dict[str, Any]:
    assert reply.status_code == 200, reply.text
    return {name: reply.json()[name] for name in INDIA}


def open_up(patch: pytest.MonkeyPatch, *codes: str) -> None:
    """As it will be once these markets are open too."""
    patch.setattr(organisations, "OPEN_MARKETS", ("NSE", *codes))


async def changes(client: Client) -> list[AuditRow]:
    query = select(AuditRow).where(AuditRow.action == "organisation.settings")
    async with client.services.sessions() as session:
        return list(await session.scalars(query.order_by(AuditRow.seq)))


async def is_answered(client: Client) -> bool:
    steps = (await client.get("/api/v1/guide")).json()["workspace"]
    return bool(next(step["done"] for step in steps if step["key"] == "company"))


async def test_everyone_reads_them_and_an_admin_changes_them(
    connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_up(monkeypatch, "BSE")
    async with connect(**SETTINGS) as client:
        who = await people(client)
        for one in who.values():
            assert answers(await one.get(PATH)) == INDIA
        for role in ("trader", "viewer"):
            assert code(await who[role].post(PATH, json=INDIA)) == (403, "forbidden")
        assert not await is_answered(who["admin"])

        # To confirm what is there is an answer too, but only the first time.
        for _ in range(2):
            assert answers(await who["admin"].post(PATH, json=INDIA)) == INDIA
        assert await is_answered(who["admin"])
        bombay = INDIA | {"home_market": "BSE"}
        assert answers(await who["admin"].post(PATH, json=bombay)) == bombay
        assert answers(await who["viewer"].get(PATH)) == bombay

        first, second = await changes(client)
        assert first.reason == "Confirmed as they were"
        assert json.loads(second.before or "") == INDIA
        assert json.loads(second.after or "") == bombay
        assert second.actor.startswith("session:a-admin:")
        entry = (await who["viewer"].get("/api/v1/audit")).json()["entries"][0]
        assert entry["reason"] == "home market from NSE to BSE"

        await make_logins_old(client)
        assert code(await who["admin"].post(PATH, json=INDIA)) == (403, "fresh_login_required")


async def test_only_what_is_open_can_be_chosen(
    connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("US_SAMPLE_MARKET", "true")  # it shows US shares, and opens no country
    async with connect(**SETTINGS) as client:
        owner = await sign_in(client)
        offered = (await owner.get(PATH)).json()["markets"]
        nse = {name: value for name, value in INDIA.items() if name != "home_market"}
        assert offered == [nse | {"code": "NSE", "name": "National Stock Exchange of India"}]
        bombay = {"home_market": "BSE"}
        for wrong in (AMERICA, bombay, *({name: value} for name, value in AMERICA.items())):
            reply = await owner.post(PATH, json=INDIA | wrong)
            assert code(reply) == (422, "invalid_request"), wrong
        assert answers(await owner.get(PATH)) == INDIA
        assert await changes(client) == []


async def test_the_currency_stays_after_a_trade(
    connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("US_SAMPLE_MARKET", "true")
    open_up(monkeypatch, "BSE", "NYSE")
    async with connect(**SETTINGS) as client:
        owner = await sign_in(client)
        assert answers(await owner.post(PATH, json=AMERICA)) == AMERICA
        assert answers(await owner.post(PATH, json=INDIA)) == INDIA
        assert (await owner.get(PATH)).json()["currency_locked"] is None
        order = {"symbol": "ZELQORA", "side": "BUY", "quantity": 1, "client_order_id": "one"}
        assert (await owner.post("/api/v1/paper/orders", json=order)).is_success
        assert (await owner.get(PATH)).json()["currency_locked"] is None  # it is still waiting
        await client.next_session()
        why = (await owner.get(PATH)).json()["currency_locked"]
        assert "has traded" in why
        reply = await owner.post(PATH, json=AMERICA)
        assert code(reply) == (409, "conflict") and reply.json()["error"]["message"] == why
        bombay = INDIA | {"home_market": "BSE"}
        assert answers(await owner.post(PATH, json=bombay)) == bombay


async def test_one_company_changes_only_its_own(
    connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_up(monkeypatch, "BSE")
    async with two(connect) as (first, other):
        assert answers(await other.get(PATH)) == INDIA  # it came without any of the four
        bombay = INDIA | {"home_market": "BSE"}
        assert answers(await other.post(PATH, json=bombay)) == bombay
        assert answers(await first.get(PATH)) == INDIA
        assert await is_answered(other) and not await is_answered(first)


async def test_the_trades_of_another_company_lock_nothing(connect: Connect) -> None:
    async with two(connect) as (first, other):
        order = {"symbol": "ZELQORA", "side": "BUY", "quantity": 1}
        assert (await first.post("/api/v1/paper/orders", json=order)).is_success
        await first.next_session()
        assert (await first.get(PATH)).json()["currency_locked"] is not None
        assert (await other.get(PATH)).json()["currency_locked"] is None


async def test_companies_from_before_are_in_india(database_url: str) -> None:
    engine = create_engine(database_url)
    await migrate(engine, "0115")
    async with engine.begin() as connection:
        await connection.execute(
            text(
                "INSERT INTO organisations (id, slug, name, created_at) "
                "VALUES ('old', 'old', 'Old', '2026-01-01 00:00:00')"
            )
        )
    await migrate(engine)
    async with engine.connect() as connection:
        query = text("SELECT country, home_market, currency, time_zone FROM organisations")
        rows = (await connection.execute(query)).all()
    await engine.dispose()
    assert rows == [("IN", "NSE", "INR", "Asia/Kolkata")] * 2  # the first one is there already
