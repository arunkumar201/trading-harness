"""World events before WorldMonitor is connected, and over a real connection once it is."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx
import pytest
from api_support import PROVIDER, Client, Connect, FakeWorldMonitor
from harness_api.app import create_app
from harness_api.db import WorldEventRow
from harness_api.services import Overrides
from harness_api.settings import Settings
from sqlalchemy import func, select

URL = "/api/v1/intelligence/events"
REAL_TITLES = {"M6.7 earthquake: Andaman Islands, India"}


async def ask(client: Client, **filters: str) -> dict[str, Any]:
    reply = await client.get(URL, params=filters)
    assert reply.status_code == 200, reply.text
    body: dict[str, Any] = reply.json()
    return body


async def stored(client: Client) -> int:
    async with client.services.sessions() as session:
        return await session.scalar(select(func.count()).select_from(WorldEventRow)) or 0


async def test_with_nothing_connected_the_events_are_marked_samples(client: Client) -> None:
    body = await ask(client)
    meta = body["meta"]
    assert meta["synthetic"] is True and meta["health"] == "not_configured"
    assert "made up" in meta["source"] and "made up" in meta["detail"]
    assert body["events"] and all(e["source"] == "Sample wire" for e in body["events"])
    assert all(e["url"] is None for e in body["events"])
    times = [e["occurred_at"] for e in body["events"]]
    assert times == sorted(times, reverse=True)
    # Only the made-up companies of the sample prices are linked to them.
    linked = {link["symbol"] for e in body["events"] for link in e["impacts"]}
    assert linked and linked <= {stock.symbol for stock in PROVIDER.instruments()}
    # The impacts read the same headlines, so the news panel can show each one once.
    impacts = (await client.get("/api/v1/intelligence/impacts")).json()["events"]
    assert {e["id"] for e in impacts} <= {e["id"] for e in body["events"]}
    assert await stored(client) == 0  # or they would pass for real ones later


async def test_samples_follow_the_filters(client: Client) -> None:
    everything = (await ask(client))["events"]
    sector = next(s.sector for s in PROVIDER.instruments() if s.symbol == "ZELQORA")
    mine = (await ask(client, symbols="ZELQORA"))["events"]
    assert mine and all({x["symbol"] for x in e["impacts"]} == {"ZELQORA"} for e in mine)
    assert all(e["linked_stocks"] == 1 for e in mine)
    assert {e["id"] for e in mine} <= {
        e["id"] for e in (await ask(client, sector=sector))["events"]
    }
    economic = (await ask(client, category="economic", severity="low"))["events"]
    assert [e["id"] for e in economic] == [
        e["id"] for e in everything if (e["category"], e["severity"]) == ("economic", "low")
    ]
    indian = (await ask(client, country="IN"))["events"]
    assert indian == [e for e in everything if e["country"] == "IN"] != everything
    assert (await ask(client, limit="2"))["events"] == everything[:2]
    assert (await ask(client, symbols="NOSUCH"))["events"] == []


async def test_samples_never_show_beside_stored_news(connect: Connect) -> None:
    async with connect(worldmonitor=FakeWorldMonitor()) as client:
        real = (await ask(client))["events"]
    async with connect() as client:
        body = await ask(client)
        assert body["events"] == real and body["meta"]["synthetic"] is False
        # Nothing fits, and that is no reason to make something up.
        body = await ask(client, symbols="NOSUCH")
        assert body["events"] == [] and body["meta"]["synthetic"] is False


async def test_no_samples_while_worldmonitor_is_down(connect: Connect) -> None:
    async with connect(worldmonitor=FakeWorldMonitor("down")) as client:
        body = await ask(client)
        assert body["events"] == []
        assert body["meta"]["health"] == "down" and body["meta"]["synthetic"] is False


@asynccontextmanager
async def app_with(settings: Settings, overrides: Overrides) -> AsyncIterator[Client]:
    app = create_app(settings, overrides)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app)
        async with Client(transport=transport, base_url="http://localhost") as client:
            client.services = app.state.services
            yield client


async def test_no_samples_beside_real_prices(database_url: str) -> None:
    settings = Settings(
        database_url=database_url,  # type: ignore[arg-type]  # Pydantic makes it a secret
        market_provider="bhavcopy",
        live_sample_ticks_per_second=0,
    )
    async with app_with(settings, Overrides(warm_up=False)) as client:
        assert client.services.provider.synthetic is False
        body = await ask(client)
        assert body["events"] == []
        meta = body["meta"]
        assert meta["synthetic"] is False and meta["health"] == "not_configured"
        assert "never shown beside real prices" in meta["detail"]


class _Handler(BaseHTTPRequestHandler):
    """Passes each call to the stand-in, so that both speak alike."""

    fake: FakeWorldMonitor

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        request = httpx.Request(
            "POST", f"http://localhost{self.path}", headers=dict(self.headers), content=body
        )
        reply = asyncio.run(self.fake.handle_async_request(request))
        content = asyncio.run(reply.aread())
        self.send_response(reply.status_code)
        for name in ("content-type", "mcp-session-id"):
            if name in reply.headers:
                self.send_header(name, reply.headers[name])
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *_: Any) -> None:
        """Says nothing in the test's output."""


@pytest.fixture(params=["json", "sse", "session"])
def server(request: pytest.FixtureRequest) -> Iterator[tuple[str, FakeWorldMonitor]]:
    """WorldMonitor's address on this computer, over real sockets."""
    fake = FakeWorldMonitor(request.param)
    handler = type("Handler", (_Handler,), {"fake": fake})
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as running:
        serving = threading.Thread(target=running.serve_forever)
        serving.start()
        yield f"http://127.0.0.1:{running.server_port}", fake
        running.shutdown()
        serving.join()


async def test_the_real_client_reads_a_server_over_http(
    connect: Connect, server: tuple[str, FakeWorldMonitor]
) -> None:
    url, fake = server
    options: dict[str, Any] = {"worldmonitor_url": url, "worldmonitor_api_key": "wm_test"}
    async with connect(worldmonitor_page_wait_seconds=10, **options) as client:
        body = await ask(client)
    assert body["meta"]["health"] == "ok" and body["meta"]["synthetic"] is False
    assert body["meta"]["source"] == "WorldMonitor"
    assert len(body["events"]) == 4
    assert {e["title"] for e in body["events"]} >= REAL_TITLES
    assert all(e["source"] != "Sample wire" for e in body["events"])
    assert {headers["x-worldmonitor-key"] for headers in fake.headers} == {"wm_test"}
    assert json.dumps(body).count("made up") == 0
