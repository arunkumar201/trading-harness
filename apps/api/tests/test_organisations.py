"""Two customers on one installation: neither one finds, changes or guesses anything of the other's.

Most of these run on SQLite, where the filter in our own code does the work alone. The app refuses
a second organisation there, so the tests put one in by hand. ``test_isolation.py`` shows what
PostgreSQL adds.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from api_support import Client, Connect, client_for
from harness_api.audit import verify
from harness_api.context import FIRST_ORGANISATION, Caller, Role, acting_as, caller
from harness_api.db import Base, OrganisationRow
from harness_api.paper import Books
from harness_api.tenancy import ELSEWHERE, OPENS, SHARED, Tenant, _criteria, _tenants
from harness_api.worker.queue import JobQueue, NewJob
from harness_api.worker.runner import JobRunner, Run
from harness_monitoring.types import Quote
from harness_research import metadata as research_metadata
from sqlalchemy import insert, text, update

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


async def test_ready_means_the_books_of_every_organisation(connect: Connect) -> None:
    async with two(connect) as (first, _):
        services = first.services
        ready = (await first.get("/readyz")).json()
        assert (ready["status"], ready["checks"]["accounts"]) == ("ok", "ok")
        with acting_as(Caller(organisation_id=BETA)):
            services.papers.ours().books = Books("differences", "They differ.", ("one",))
        services.other_accounts._found = None  # an answer is kept for some seconds
        answer = await first.get("/readyz")
        assert answer.status_code == 200
        assert (answer.json()["status"], answer.json()["checks"]["books"]) == ("degraded", "ok")
        assert answer.json()["checks"]["accounts"] == "differences"
        # Anybody may ask, so it doesn't say whose.
        assert BETA not in answer.text and "Beta" not in answer.text


def test_a_kept_filter_is_only_for_its_organisation_and_purpose() -> None:
    tables = tuple(_tenants(Tenant))

    def values(organisation: str, purpose: Any = "") -> set[str]:
        found = _criteria(organisation, purpose, tables)
        assert found is _criteria(organisation, purpose, tables)
        return {
            value for option in found for value in option.where_criteria.compile().params.values()
        }

    assert values("alpha") == {"alpha"} and values("beta") == {"beta"}
    everything = len(_criteria("alpha", "", tables))
    assert everything == len(tables)
    assert len(_criteria("alpha", "jobs", tables)) == everything - len(OPENS["jobs"])


def test_every_table_is_shared_or_a_customers() -> None:
    """A new table must say which it is, or it could hold a customer's rows with no filter."""
    customers = {
        m.class_.__tablename__ for m in Base.registry.mappers if issubclass(m.class_, Tenant)
    }
    assert customers.isdisjoint(SHARED)
    assert set(Base.metadata.tables) == customers | SHARED
    assert set(research_metadata.tables) == ELSEWHERE
    assert set().union(*OPENS.values()) <= customers | ELSEWHERE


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


@pytest.mark.parametrize("who", [Caller(), Caller("token"), Caller("local")])
def test_a_caller_without_an_organisation_is_the_first_ones(who: Caller) -> None:
    assert who.organisation_id == FIRST_ORGANISATION


async def make_records(client: Client) -> dict[str, str]:
    """One of everything a person can have. Returns the ids."""
    chat = await client.ask("show the market overview")
    run = await client.post("/api/v1/research/backtests", json={"strategy": "momentum"})
    assert run.status_code == 202
    layout = {
        "version": 1,
        "name": "Mine",
        "panels": ["watchlist"],
        "sizes": {"columns": {"left": 40, "centre": 60}},
        "chart": {"timeframe": "15m", "style": "line", "indicators": {"rsi": False}},
    }
    assert (await client.post("/api/v1/preferences/layouts", json=layout)).status_code == 200
    watched = {"symbols": ["ZELQORA"], "version": 0}
    assert (await client.post("/api/v1/preferences/watchlist", json=watched)).status_code == 200
    started = await client.post(
        "/api/v1/tools/start_research", json={"arguments": {"symbol": "ZELQORA"}}
    )
    return {
        "chat": dict(chat)["conversation"]["id"],
        "backtest": run.json()["id"],
        "research": started.json()["data"]["run_id"],
    }


async def test_nobody_reaches_the_records_of_another_organisation(connect: Connect) -> None:
    """Also with the right id, which is what somebody who saw a link would try."""
    async with two(connect) as (first, other):
        theirs = await make_records(first)
        chats, runs = "/api/v1/chat/conversations", "/api/v1/research/backtests"
        assert (await other.get(chats)).json()["conversations"] == []
        assert (await other.get(f"{chats}?search=market")).json()["conversations"] == []
        assert (await other.get(runs)).json() == {"runs": [], "jobs": []}
        assert (await other.get("/api/v1/preferences/watchlist")).json()["symbols"] is None
        assert (await other.get("/api/v1/preferences/layouts")).json()["layouts"] == []
        chat, run = f"{chats}/{theirs['chat']}", f"{runs}/{theirs['backtest']}"
        assert (await other.get(chat)).status_code == 404
        assert (await other.patch(chat, json={"title": "Mine now"})).status_code == 404
        assert (await other.delete(chat)).status_code == 404
        ask = {"message": "go on", "conversation_id": theirs["chat"]}
        assert (await other.post("/api/v1/chat", json=ask)).status_code == 404
        assert (await other.get(run)).status_code == 404
        assert (await other.post(f"{run}/cancel")).status_code == 404
        for tool in ("get_research_report", "cancel_research"):
            body = {"arguments": {"run_id": theirs["research"]}}
            assert (await other.post(f"/api/v1/tools/{tool}", json=body)).status_code == 400
        # And nothing happened to them.
        assert (await first.get(chat)).json()["title"] == "show the market overview"
        assert (await first.get(run)).json()["state"] == "queued"


async def test_the_same_backtest_in_two_organisations_is_two_runs(connect: Connect) -> None:
    async with two(connect) as (first, other):
        ids = {(await make_records(client))["backtest"] for client in (first, other)}
        assert len(ids) == 2


async def test_one_customers_waiting_backtests_leave_room_for_anothers(connect: Connect) -> None:
    async with two(connect, backtests_waiting=1) as (first, other):
        runs = "/api/v1/research/backtests"
        assert (await first.post(runs, json={"strategy": "momentum"})).status_code == 202
        more = await first.post(runs, json={"strategy": "momentum", "force": True})
        assert more.status_code == 429
        assert (await other.post(runs, json={"strategy": "momentum"})).status_code == 202


async def test_a_job_works_as_the_organisation_that_asked(connect: Connect) -> None:
    async with two(connect) as (_, other):
        sessions = other.services.sessions
        with acting_as(Caller(organisation_id=BETA)):
            await JobQueue.ours(sessions).add(NewJob("backtest:x", "look"))
        await JobQueue(sessions).add(NewJob("daily:x", "look"))
        assert await JobQueue.ours(sessions).get("backtest:x") is None  # the first one looks
        seen: dict[str, str] = {}

        async def look(run: Run) -> None:
            seen[run.key] = caller().organisation_id
            if len(seen) == 2:
                stop.set()

        stop = asyncio.Event()
        async with asyncio.timeout(10):
            await JobRunner(JobQueue(sessions), {"look": look}, poll_seconds=0.01).work(stop)
        assert seen == {"backtest:x": BETA, "daily:x": FIRST_ORGANISATION}


ORDERS = "/api/v1/paper/orders"
ORDER = {"symbol": "ZELQORA", "side": "BUY", "quantity": 2}


async def account(client: Client) -> dict[str, Any]:
    return (await client.get("/api/v1/paper/account")).json()


async def test_each_organisation_trades_on_its_own_account(connect: Connect) -> None:
    async with two(connect) as (first, other):
        mine, theirs = [
            (await client.post(ORDERS, json=ORDER)).json()["id"] for client in (first, other)
        ]
        assert mine != theirs
        for client, order in ((first, mine), (other, theirs)):
            assert [o["id"] for o in (await client.get(ORDERS)).json()["orders"]] == [order]
            assert [o["id"] for o in (await account(client))["orders"]] == [order]
        assert (await other.delete(f"{ORDERS}/{mine}")).status_code == 404
        assert (await other.get(f"{ORDERS}?cursor={mine}")).status_code == 422
        seen = await other.post("/api/v1/tools/get_paper_account", json={"arguments": {}})
        assert mine not in seen.text and theirs in seen.text
        # It fills where it was placed, and nowhere else.
        await first.next_session()
        assert [p["quantity"] for p in (await account(first))["positions"]] == [2]
        await other.delete(f"{ORDERS}/{theirs}")
        for client in (first, other):
            assert (await client.get("/api/v1/paper/performance")).status_code == 200


async def test_a_stop_and_the_limits_hold_for_one_organisation(connect: Connect) -> None:
    async with two(connect) as (first, other):
        stop = {"state": "HALTED", "reason": "A look at the books"}
        assert (await other.post("/api/v1/paper/trading-state", json=stop)).status_code == 200
        assert (await account(first))["trading_state"] == "ACTIVE"
        assert (await other.post(ORDERS, json=ORDER)).json()["status"] == "REJECTED"
        assert (await first.post(ORDERS, json=ORDER)).json()["status"] != "REJECTED"
        limits = (await account(other))["limits"] | {"max_order_value": "1000.00"}
        change = {"limits": limits, "reason": "Smaller orders"}
        assert (await other.post("/api/v1/paper/limits", json=change)).status_code == 200
        assert (await account(first))["limits"]["max_order_value"] != "1000.00"


async def test_a_change_and_a_reset_hold_for_one_organisation(connect: Connect) -> None:
    async with two(connect) as (first, other):
        mine = (await first.post(ORDERS, json=ORDER)).json()
        path = f"{ORDERS}/{mine['id']}"
        assert (await other.patch(path, json={"quantity": 1})).status_code == 404
        again = {"starting_cash": 50_000, "reason": "Start again"}
        assert (await other.post("/api/v1/paper/reset", json=again)).status_code == 200
        assert (await account(other))["cash"] == "50000.00"
        kept = await account(first)
        assert (kept["cash"], kept["reset_at"]) == ("1000000.00", None)
        assert kept["orders"] == [mine]


async def test_a_draft_of_another_organisation_can_not_be_confirmed(connect: Connect) -> None:
    async with two(connect) as (first, other):
        ticket = await first.post("/api/v1/tools/draft_paper_order", json={"arguments": ORDER})
        draft = ticket.json()["data"]["draft"]
        press = {"draft_hash": draft["draft_hash"]}
        path = f"/api/v1/paper/drafts/{draft['id']}"
        assert (await other.post(f"{path}/confirm", json=press)).status_code == 404
        assert (await other.delete(path)).status_code == 404
        assert (await account(other))["orders"] == []
        assert (await first.post(f"{path}/confirm", json=press)).status_code == 200


async def test_an_account_refuses_to_work_for_another_organisation(connect: Connect) -> None:
    """If the wrong one were ever picked, it must not open a second account under the same id."""
    async with two(connect) as (first, _):
        paper = first.services.paper
        with acting_as(Caller(organisation_id=BETA)):
            assert first.services.paper is not paper
            with pytest.raises(RuntimeError, match="another organisation"):
                await paper.snapshot()


async def test_the_activity_log_is_each_organisations_own(connect: Connect) -> None:
    async with two(connect) as (first, other):
        order = (await first.post(ORDERS, json=ORDER)).json()["id"]
        await other.post("/api/v1/paper/trading-state", json={"state": "HALTED", "reason": "Lunch"})
        await sign_in(client_for(first), "asha", "wrong password", "gamma")
        logs = [(await client.get("/api/v1/audit")).json()["entries"] for client in (first, other)]
        actions = [{entry["action"] for entry in log} for log in logs]
        assert "order.place" in actions[0] and "order.place" not in actions[1]
        assert "trading.halted" in actions[1] and "trading.halted" not in actions[0]
        assert order not in str(logs[1])
        assert {e["seq"] for e in logs[0]}.isdisjoint(e["seq"] for e in logs[1])
        # The stranger at an address that is nobody's is in neither.
        assert all("session.refused" not in seen for seen in actions)
        assert (await verify(first.services.sessions)).ok  # one chain through all of them


async def test_a_row_can_not_be_moved_to_another_organisation(connect: Connect) -> None:
    async with two(connect) as (first, _):
        if first.services.engine.dialect.name != "sqlite":
            pytest.skip("it takes off the triggers of SQLite")
        async with first.services.sessions.begin() as session:
            for trigger in await session.scalars(
                text(
                    "SELECT name FROM sqlite_master WHERE type = 'trigger' "
                    "AND tbl_name = 'audit_log'"
                )
            ):
                await session.execute(text(f"DROP TRIGGER {trigger}"))
            await session.execute(
                text("UPDATE audit_log SET organisation_id = 'default' WHERE organisation_id = :b"),
                {"b": BETA},
            )
        assert not (await verify(first.services.sessions)).ok


async def run_tool(client: Client, tool: str, **arguments: Any) -> dict[str, Any]:
    reply = await client.post(f"/api/v1/tools/{tool}", json={"arguments": arguments})
    assert reply.status_code == 200, reply.text
    return reply.json()["data"]


async def test_alerts_and_their_messages_stay_in_their_organisation(connect: Connect) -> None:
    # Without live prices an alert on a price is refused.
    async with two(connect, live_sample_ticks_per_second=1) as (first, other):
        rule = {
            "name": "Any price",
            "instrument_id": "NSE:ZELQORA",
            "trigger": {"kind": "price_level", "side": "above", "level": "0.05"},
        }
        mine = (await run_tool(first, "create_alert", **rule))["alert"]["id"]
        assert (await run_tool(other, "list_alerts"))["alerts"] == []
        for tool in ("delete_alert", "set_alert_enabled"):
            arguments = {"alert_id": mine} | ({"enabled": False} if tool[0] == "s" else {})
            reply = await other.post(f"/api/v1/tools/{tool}", json={"arguments": arguments})
            assert reply.status_code == 400
        desk = first.services.alerts_by_organisation
        assert desk is not None
        with acting_as(Caller(organisation_id=BETA)):
            theirs = await desk.ours()
        assert theirs is not desk.first
        # It fires where it was made, and the message goes there alone.
        quote = Quote(
            instrument_id="NSE:ZELQORA",
            price=Decimal("100"),
            exchange_ts=datetime.now(UTC),
            received_ts=datetime.now(UTC),
            source="test",
            is_sample=True,
        )
        assert theirs.service.engine.watched_instruments() == ()
        theirs.service.on_quote(quote)
        assert (await run_tool(other, "list_notifications"))["notifications"] == []
        assert [a["id"] for a in (await run_tool(first, "list_alerts"))["alerts"]] == [mine]


async def test_only_the_first_organisation_uses_the_channels_of_the_settings(
    connect: Connect,
) -> None:
    async with two(connect) as (first, _):
        desk = first.services.alerts_by_organisation
        assert desk is not None
        with acting_as(Caller(organisation_id=BETA)):
            theirs = await desk.ours()
        assert [channel.name for channel in theirs.service.channels if channel.enabled] == [
            "in_app"
        ]
