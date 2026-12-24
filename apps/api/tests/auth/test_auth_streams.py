"""An open stream ends when the person signs out, runs out of time or loses the role."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from datetime import timedelta

import pytest
from api_support import Client, Connect, ScriptedModel, Step, client_for
from harness_api.auth.streams import while_allowed
from harness_api.db import LoginSessionRow
from sqlalchemy import select, update

PASSWORD = "correct horse battery"
OWN = {"Origin": "http://localhost"}
STREAM = "/api/v1/analysis/stream?symbols=ZELQORA"
TOKEN = {"Authorization": "Bearer script-token"}


@pytest.fixture(autouse=True)
def _check_often(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("harness_api.auth.streams.CHECK_SECONDS", 0.05)


async def sign_in(client: Client, name: str | None = None) -> None:
    body = {"password": PASSWORD, "name": name}
    assert (await client.post("/api/v1/session", json=body, headers=OWN)).status_code == 204


async def sign_out(client: Client) -> None:
    assert (await client.delete("/api/v1/session", headers=OWN)).status_code == 204


async def expire(client: Client) -> None:
    async with client.services.sessions.begin() as session:
        row = (await session.scalars(select(LoginSessionRow))).one()
        await session.execute(
            update(LoginSessionRow).values(expires_at=row.expires_at - timedelta(hours=13))
        )


@pytest.mark.parametrize("end", [sign_out, expire])
async def test_the_analysis_stream_ends_with_the_session(
    connect: Connect, end: Callable[[Client], Awaitable[None]]
) -> None:
    async with connect(harness_password=PASSWORD) as client:
        await sign_in(client)
        reading = asyncio.create_task(client.get(STREAM))
        await asyncio.sleep(0.3)
        assert not reading.done()
        await end(client)
        reply = await asyncio.wait_for(reading, 5)
        assert reply.status_code == 200 and reply.text.startswith("event: update")
        assert (await client.get(STREAM)).status_code == 401


async def test_the_chat_stops_with_the_session(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("late", wait=30)])
    async with connect(model, harness_password=PASSWORD) as client:
        await sign_in(client)
        body = {"message": "hello"}
        asking = asyncio.create_task(client.post("/api/v1/chat", json=body, headers=OWN))
        await asyncio.sleep(0.3)
        assert not asking.done()
        await sign_out(client)
        reply = await asyncio.wait_for(asking, 5)
        assert "event: conversation" in reply.text and "late" not in reply.text


async def test_the_chat_stops_with_the_role(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("late", wait=30)])
    async with connect(model, harness_password=PASSWORD) as client:
        await sign_in(client)
        for name, role in (("boss", "admin"), ("asha", "trader")):
            person = {"name": name, "role": role, "password": PASSWORD, "temporary": False}
            reply = await client.post("/api/v1/users", json=person, headers=OWN)
            assert reply.status_code == 201
        asha = client_for(client)
        await sign_in(asha, "asha")
        body = {"message": "hello"}
        asking = asyncio.create_task(asha.post("/api/v1/chat", json=body, headers=OWN))
        await asyncio.sleep(0.3)
        assert not asking.done()
        role = {"role": "viewer"}
        changed = await client.patch("/api/v1/users/asha", json=role, headers=OWN)
        assert changed.status_code == 200
        reply = await asyncio.wait_for(asking, 5)
        assert "late" not in reply.text


async def test_an_open_stream_does_not_keep_a_session_alive(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        await sign_in(client)
        reading = asyncio.create_task(client.get(STREAM))
        await asyncio.sleep(0.2)
        async with client.services.sessions.begin() as session:
            row = (await session.scalars(select(LoginSessionRow))).one()
            idle = row.last_seen_at - timedelta(minutes=59)
            await session.execute(update(LoginSessionRow).values(last_seen_at=idle))
        await asyncio.sleep(0.3)
        async with client.services.sessions() as session:
            assert await session.scalar(select(LoginSessionRow.last_seen_at)) == idle
        await sign_out(client)
        await asyncio.wait_for(reading, 5)


async def test_a_token_keeps_its_stream(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD, harness_api_token="script-token") as client:
        reading = asyncio.create_task(client.get(STREAM, headers=TOKEN))
        await asyncio.sleep(0.4)
        assert not reading.done()
        reading.cancel()


async def test_a_stream_passes_through_whole_and_is_closed() -> None:
    closed: list[str] = []

    async def numbers(count: int) -> AsyncGenerator[bytes]:
        try:
            for number in range(count):
                await asyncio.sleep(0.02)
                yield str(number).encode()
        finally:
            closed.append("yes")

    async def yes() -> bool:
        return True

    async def no() -> bool:
        return False

    assert [item async for item in while_allowed(numbers(6), yes)] == [b"%d" % n for n in range(6)]
    assert len([item async for item in while_allowed(numbers(1000), no)]) < 5
    assert closed == ["yes", "yes"]
