"""Notifications: one feed for each person, from the account's events and the alerts."""

from __future__ import annotations

import asyncio
from contextlib import aclosing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import orjson
import pytest
from api_support import Client, Connect
from auth.test_auth_roles import PASSWORD, people
from harness_api.context import Caller, acting_as
from harness_api.db import NotificationRow, OutboxRow
from harness_api.notify.feed import KEEP
from sqlalchemy import func, select, update
from test_organisations import BETA, two

URL = "/api/v1/notifications"
ORDER = {"symbol": "ZELQORA", "side": "BUY", "quantity": 1}


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.integration)])
def database_url(request: pytest.FixtureRequest, tmp_path: Path) -> str:
    """On PostgreSQL with the login of the app, for which row security counts."""
    if request.param == "postgres":
        return str(request.getfixturevalue("postgres_as_app"))
    return f"sqlite+aiosqlite:///{tmp_path / 'data' / 'test.db'}"


async def told(client: Client, **params: Any) -> dict[str, Any]:
    """The page, once everything that was saved has been read."""
    await client.services.fan_out.look()
    answer = await client.get(URL, params=params)
    assert answer.is_success, answer.text
    page: dict[str, Any] = answer.json()
    return page


async def fill_one(client: Client) -> str:
    placed = await client.post("/api/v1/paper/orders", json=ORDER)
    assert placed.is_success, placed.text
    await client.next_session()
    return str(placed.json()["id"])


async def test_a_fill_is_told_once_and_marked_as_a_sample(client: Client) -> None:
    order = await fill_one(client)
    page = await told(client)
    (filled,) = [n for n in page["notifications"] if n["type"] == "order.filled.v1"]
    assert filled["title"].startswith("Bought 1 ZELQORA at ₹")
    assert (filled["kind"], filled["severity"], filled["ref_id"]) == ("order", "info", order)
    assert (filled["instrument_id"], filled["is_sample"]) == ("NSE:ZELQORA", True)
    assert page["unread"] == len(page["notifications"])

    async with client.services.sessions.begin() as session:  # as after a restored backup
        await session.execute(update(OutboxRow).values(told_at=None))
    assert await told(client) == page


async def test_pages_and_reading(client: Client) -> None:
    for state in ("HALTED", "ACTIVE", "HALTED"):
        body = {"state": state, "reason": f"now {state}"}
        assert (await client.post("/api/v1/paper/trading-state", json=body)).is_success
    first = await told(client, limit=2)
    assert [n["severity"] for n in first["notifications"]] == ["critical", "info"]
    assert first["notifications"][0]["body"] == "now HALTED"
    assert first["unread"] == 3
    rest = await told(client, limit=2, before=first["next"])
    assert (len(rest["notifications"]), rest["next"]) == (1, None)

    newest, middle = first["notifications"]
    one = await client.post(f"{URL}/read", json={"ids": [newest["id"], "made-up"]})
    assert one.json() == {"unread": 2}
    unread = await told(client, unread=True)
    assert newest["id"] not in {n["id"] for n in unread["notifications"]}
    assert (await client.post(f"{URL}/read", json={"up_to": middle["seq"]})).json() == {"unread": 0}
    for body in ({}, {"ids": ["x"], "up_to": 1}, {"ids": []}):
        assert (await client.post(f"{URL}/read", json=body)).status_code in (400, 422)


async def test_each_person_has_their_own(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as own:
        browsers = await people(own)
        stop = {"state": "HALTED", "reason": "x"}
        assert (await browsers["trader"].post("/api/v1/paper/trading-state", json=stop)).is_success
        mine = (await told(browsers["viewer"]))["notifications"]
        await browsers["viewer"].post(f"{URL}/read", json={"ids": [mine[0]["id"]]})
        theirs = await told(browsers["trader"])
        assert (theirs["unread"], theirs["notifications"][0]["read_at"]) == (1, None)
        # An id of somebody else's changes nothing.
        await browsers["viewer"].post(
            f"{URL}/read", json={"ids": [theirs["notifications"][0]["id"]]}
        )
        assert (await told(browsers["trader"]))["unread"] == 1


async def test_another_organisation_hears_nothing(connect: Connect) -> None:
    async with two(connect) as (first, other):
        assert (
            await other.post("/api/v1/paper/trading-state", json={"state": "HALTED", "reason": "x"})
        ).is_success
        assert (await told(other))["unread"] == 1
        assert (await told(first))["notifications"] == []


async def test_an_alert_is_told_once(client: Client) -> None:
    alerts = client.services.alerts
    assert alerts is not None
    service = alerts.service

    def fire(number: int) -> None:
        service._outbox.enqueue(
            dedupe_key=f"k{number}",
            kind="alert",
            title=f"ZELQORA above {number}",
            body="It is.",
            severity="warning",
            channels=("in_app",),
            instrument_id="NSE:ZELQORA",
            ref_id=f"firing-{number}",
            is_sample=True,
        )
        service._wake()

    for number in range(2):
        fire(number)
        for _ in range(100):
            page = await told(client)
            if len(page["notifications"]) == number + 1:
                break
            await asyncio.sleep(0.05)
        assert len(page["notifications"]) == number + 1
        newest = page["notifications"][0]
        assert (newest["kind"], newest["type"]) == ("alert", "alert.raised.v1")
        assert newest["title"] == f"[SAMPLE] ZELQORA above {number}"


def read(piece: bytes) -> tuple[str, Any]:
    lines = dict(line.split(b": ", 1) for line in piece.strip().split(b"\n"))
    return lines[b"event"].decode(), orjson.loads(lines[b"data"])


async def test_the_stream_tells_what_is_new_and_what_was_missed(client: Client) -> None:
    services = client.services
    stop = {"state": "HALTED", "reason": "x"}
    go = {"state": "ACTIVE", "reason": "y"}
    caller = Caller(kind="local", role=None, user_id="owner")
    with acting_as(caller):
        async with aclosing(services.feed.follow(None)) as stream:
            assert read(await anext(stream)) == ("unread", {"unread": 0})
            following = asyncio.ensure_future(anext(stream))
            await asyncio.sleep(0)
            await client.post("/api/v1/paper/trading-state", json=stop)
            async with asyncio.timeout(5):  # sooner than the next look without a wake
                name, first = read(await following)
            assert (name, first["severity"]) == ("notification", "critical")
            assert read(await anext(stream)) == ("unread", {"unread": 1})
        await client.post("/api/v1/paper/trading-state", json=go)
        await services.fan_out.look()
        async with aclosing(services.feed.follow(first["seq"])) as stream:
            _, missed = read(await anext(stream))
            assert missed["seq"] > first["seq"]
        assert not services.feed._following


async def test_old_ones_go(client: Client) -> None:
    await client.post("/api/v1/paper/trading-state", json={"state": "HALTED", "reason": "x"})
    await told(client)
    async with client.services.sessions.begin() as session:
        await session.execute(
            update(NotificationRow).values(created_at=datetime.now(UTC) - KEEP * 1.1)
        )
    client.services.fan_out._pruned_at = None
    await client.services.fan_out._prune()
    async with client.services.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(NotificationRow)) == 0


async def test_one_event_that_can_not_be_read_holds_up_nobody(connect: Connect) -> None:
    async with two(connect) as (first, other):
        for client in (first, other):
            await client.post(
                "/api/v1/paper/trading-state", json={"state": "HALTED", "reason": "x"}
            )
        with acting_as(Caller(organisation_id=BETA)):
            async with first.services.sessions.begin() as session:
                row = (await session.scalars(select(OutboxRow))).all()[-1]
                await session.execute(
                    update(OutboxRow)
                    .where(OutboxRow.seq == row.seq)
                    .values(payload={**row.payload, "payload": {}}, told_at=None)
                )
        assert (await told(first))["unread"] == 1
        assert await first.services.fan_out.look() == 0
