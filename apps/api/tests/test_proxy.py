"""The address of a person behind the web container, and nobody else's word for one."""

from __future__ import annotations

import asyncio
import socket
from typing import Any

import pytest
from api_support import Client, Connect, client_for
from harness_api.db import AuditRow
from sqlalchemy import select

PASSWORD = "correct horse battery"
SESSION = "/api/v1/session"
WEB = "172.20.0.7"
GATEWAY = "172.20.0.1"  # where calls to the API's own port on the host seem to come from


@pytest.fixture(autouse=True)
def _docker_names(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Docker's DNS, which knows the web container only."""
    names = {"web": WEB}

    async def look_up(_: Any, host: str, *__: Any, **___: Any) -> list[Any]:
        if host not in names:
            raise socket.gaierror("not known")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (names[host], 0))]

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", look_up)
    return names


async def log_in(client: Client, person: str, password: str = "") -> int:
    headers = {"Origin": "http://localhost", "X-Forwarded-For": person}
    reply = await client.post(SESSION, json={"password": password or "nope"}, headers=headers)
    client.cookies.clear()
    return reply.status_code


async def test_wrong_tries_lock_out_one_person_and_not_everyone(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD, trusted_proxy="web") as client:
        web = client_for(client, address=WEB)
        assert [await log_in(web, "203.0.113.7") for _ in range(6)] == [401] * 5 + [429]
        assert await log_in(web, "203.0.113.8", PASSWORD) == 204
        async with client.services.sessions() as session:
            row = await session.scalar(select(AuditRow).where(AuditRow.action == "session.login"))
        assert row is not None and row.after is not None and "203.0.113.8" in row.after


@pytest.mark.parametrize("host", ["web", "gone", None])
async def test_a_call_straight_to_the_api_cannot_choose_its_address(
    connect: Connect, host: str | None
) -> None:
    async with connect(harness_password=PASSWORD, trusted_proxy=host) as client:
        direct = client_for(client, address=GATEWAY)
        tries = [await log_in(direct, f"203.0.113.{i}") for i in range(6)]
        assert tries == [401] * 5 + [429]


async def test_the_web_container_may_come_back_with_another_address(
    connect: Connect, _docker_names: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("harness_api.proxy._LOOK_EVERY", -1)
    async with connect(harness_password=PASSWORD, trusted_proxy="web") as client:
        old, new = client_for(client, address=WEB), client_for(client, address="172.20.0.9")
        _docker_names["web"] = "172.20.0.9"
        assert [await log_in(new, f"203.0.113.{i}") for i in range(6)] == [401] * 6
        assert [await log_in(old, f"203.0.113.{i}") for i in range(6)] == [401] * 5 + [429]
