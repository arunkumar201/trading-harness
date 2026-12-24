"""What anyone but an admin reads names no setting, command or file of the server."""

from __future__ import annotations

import re

import pytest
from api_support import Client, Connect, client_for

PASSWORD = "correct horse battery"
OWN = {"Origin": "http://localhost"}
OF_A_DEVELOPER = re.compile(r"\b[A-Z]{2,}_[A-Z_]+\b|\.env\b|python -m|scripts/|backend|worker's")


async def _viewer(client: Client) -> Client:
    owner = client_for(client)
    owner.headers.update(OWN)
    assert (await owner.post("/api/v1/session", json={"password": PASSWORD})).status_code == 204
    for name, role in (("asha", "admin"), ("ravi", "viewer")):
        person = {"name": name, "role": role, "password": PASSWORD, "temporary": False}
        assert (await owner.post("/api/v1/users", json=person)).status_code == 201
    viewer = client_for(client)
    viewer.headers.update(OWN)
    reply = await viewer.post("/api/v1/session", json={"name": "ravi", "password": PASSWORD})
    assert reply.status_code == 204
    return viewer


async def test_a_viewer_reads_no_setting_or_command(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        viewer = await _viewer(client)
        for path in ("services", "data/status", "forecasts/rankings", "forecasts/stocks/ZELQORA"):
            reply = await viewer.get(f"/api/v1/{path}")
            assert not OF_A_DEVELOPER.search(reply.text), path


@pytest.mark.parametrize("path", ["paper/account", "users"])
async def test_a_stranger_is_told_nothing_about_the_settings(client: Client, path: str) -> None:
    other = client_for(client, "http://localhost", "203.0.113.7")
    reply = await other.get(f"/api/v1/{path}")
    assert reply.status_code == 403
    assert not OF_A_DEVELOPER.search(reply.text)
