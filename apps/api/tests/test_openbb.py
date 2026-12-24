"""Macro series from an OpenBB service that is only pretended here."""

from __future__ import annotations

import asyncio
import base64
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from api_support import Client, Connect, until
from harness_api.db import create_engine, create_sessions, migrate
from harness_api.openbb.client import NoAnswer, OpenBBClient, OpenBBError, Point
from harness_api.openbb.job import KIND, plan
from harness_api.openbb.store import MacroStore
from harness_api.worker.jobs import all_jobs
from harness_api.worker.queue import JobQueue, JobStatus, NewJob
from harness_api.worker.runner import JobRunner

SWITCH = "/api/v1/integrations/openbb"
SERIES = "/api/v1/macro/series"
TODAY = datetime.now(UTC).date()
ENV = {"OPENBB_URL": "http://openbb.test", "OPENBB_USERNAME": "me", "OPENBB_PASSWORD": "a-secret"}


class FakeOpenBB(httpx.AsyncBaseTransport):
    """Answers as OpenBB 5 did on 24 December 2026: its licence, its sources and one series."""

    def __init__(self) -> None:
        self.licence = "Apache-2.0"
        self.providers = ["fred"]
        self.values = {TODAY - timedelta(days=n): 4.0 + n / 100 for n in range(1, 6)}
        self.down = self.no_key = False
        self.asked: list[str] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("refused")
        path = request.url.path
        if path == "/openapi.json":
            return httpx.Response(200, json={"info": {"license": {"name": self.licence}}})
        given = request.headers.get("authorization", "")
        if given != "Basic " + base64.b64encode(b"me:a-secret").decode():
            return httpx.Response(401, json={"detail": "Not authenticated"})
        if path == "/api/v1/coverage/providers":
            return httpx.Response(200, json={name: [] for name in self.providers})
        assert path == "/api/v1/economy/fred_series"
        if self.no_key:
            detail = "Missing credential 'fred_api_key'. Check https://fred.stlouisfed.org"
            return httpx.Response(400, json={"detail": detail})
        name = request.url.params["symbol"]
        self.asked.append(name)
        if name == "DHHNGSP":  # one source that fails leaves the others
            return httpx.Response(500, json={"detail": "x"})
        rows: list[dict[str, Any]] = [{"date": str(d), name: v} for d, v in self.values.items()]
        return httpx.Response(200, json={"results": [*rows, {"date": str(TODAY), name: None}]})


def client_of(fake: FakeOpenBB, key: str = ENV["OPENBB_PASSWORD"]) -> OpenBBClient:
    return OpenBBClient("http://openbb.test", "me", key, transport=fake)


async def turn_on(client: Client, fake: FakeOpenBB, **settings: Any) -> dict[str, Any]:
    client.services.overrides.transports = {"openbb": fake}
    body = {"revision": 0, "enabled": True, "settings": {"terms_checked": True, **settings}}
    reply = await client.patch(SWITCH, json=body)
    assert reply.status_code == 200, reply.text
    view: dict[str, Any] = reply.json()
    return view


async def collect(client: Client) -> dict[str, Any]:
    services = client.services
    queue, stop = JobQueue(services.sessions), asyncio.Event()
    await queue.add(NewJob("macro:now", KIND))
    functions, _ = all_jobs(services, queue)
    runner = JobRunner(queue, functions, poll_seconds=0.02, is_on=services.integrations.job_is_on)
    working = asyncio.create_task(runner.work(stop))

    async def done() -> bool:
        job = await queue.get("macro:now")
        return job is not None and job.status is JobStatus.DONE

    try:
        await until(done)
    finally:
        stop.set()
        await working
    job = await queue.get("macro:now")
    assert job is not None
    return dict(job.progress)


async def test_from_the_switch_to_the_screen(connect: Connect, monkeypatch: Any) -> None:
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    fake = FakeOpenBB()
    async with connect() as client:
        assert (await client.get(SERIES)).json()["error"]["code"] == "integration_off"
        view = await turn_on(client, fake)
        assert {p["process"]: p["state"] for p in view["processes"]}["api"] == "live"
        listed = (await client.get(SERIES)).json()
        assert "DGS10" in {row["id"] for row in listed["series"]}
        assert all(row["value"] is None for row in listed["series"])

        progress = await collect(client)
        assert [text.split(":")[0] for text in progress["failed"]] == ["DHHNGSP"]
        assert not any(name.startswith("IND") for name in fake.asked)  # off until chosen
        # It answers, yet not everything came, and the operator is told which and why.
        await client.services.integrations.check()
        (view,) = [
            one
            for one in (await client.get("/api/v1/integrations")).json()["integrations"]
            if one["id"] == "openbb"
        ]
        state = next(one for one in view["processes"] if one["process"] == "api")
        assert state["state"] == "degraded"
        assert state["detail"].startswith("1 series could not be read last time. DHHNGSP: OpenBB")

        rows = {row["id"]: row for row in (await client.get(SERIES)).json()["series"]}
        assert (rows["DCOILBRENTEU"]["value"], rows["DCOILBRENTEU"]["previous"]) == (4.01, 4.02)
        assert rows["DCOILBRENTEU"]["day"] == str(TODAY - timedelta(days=1))
        assert not rows["DCOILBRENTEU"]["old"] and rows["DHHNGSP"]["value"] is None

        one = (await client.get(f"{SERIES}/DCOILBRENTEU")).json()
        assert len(one["points"]) == 5
        fuel = next(link for link in one["links"] if link["symbol"] == "IOC")
        assert fuel["when_up"] == "down"
        assert "not endorsed" in one["meta"]["notice"]
        assert (await client.get(f"{SERIES}/INDIRLTLT01STM")).status_code == 404

        tools = {tool["name"] for tool in (await client.get("/api/v1/tools")).json()["tools"]}
        assert "get_macro_series" not in tools  # the chat reads them only when allowed
        body = {"revision": 1, "settings": {"chat_may_read": True}}
        assert (await client.patch(SWITCH, json=body)).status_code == 200
        run = await client.post(
            "/api/v1/tools/get_macro_series", json={"arguments": {"series_id": "dgs10"}}
        )
        assert run.status_code == 200 and run.json()["data"]["points"][-1]["value"] == 4.01
        assert (await client.post("/api/v1/tools/list_macro_series", json={"arguments": {}})).json()

        assert (await client.patch(SWITCH, json={"revision": 2, "enabled": False})).is_success
        assert (await client.get(SERIES)).status_code == 409


async def test_without_its_service_it_shows_a_sample_beside_made_up_prices(
    connect: Connect,
) -> None:
    async with connect() as client:
        body = {"revision": 0, "enabled": True, "settings": {"chat_may_read": True}}
        assert (await client.patch(SWITCH, json=body)).is_success
        assert client.services.integrations.state("openbb") == "degraded"
        listed = (await client.get(SERIES)).json()
        assert listed["meta"]["synthetic"] and "made up" in listed["meta"]["notice"]
        assert all(row["title"].startswith("Sample: ") for row in listed["series"])
        assert all(row["value"] and len(row["recent"]) == 30 for row in listed["series"])
        one = (await client.get(f"{SERIES}/DCOILBRENTEU?days=90")).json()
        assert one["meta"]["synthetic"] and 60 < len(one["points"]) < 70 and one["links"]
        run = await client.post(
            "/api/v1/tools/get_macro_series", json={"arguments": {"series_id": "FEDFUNDS"}}
        )
        assert run.json()["synthetic"] and run.json()["source"] == "Sample macro series"


async def test_it_needs_setup_until_the_service_answers(connect: Connect, monkeypatch: Any) -> None:
    async with connect(market_provider="bhavcopy") as client:
        body = {"revision": 0, "enabled": True, "settings": {"terms_checked": True}}
        view = (await client.patch(SWITCH, json=body)).json()
        assert "OPENBB_URL" in view["detail"] or view["state"] == "starting"
        assert client.services.integrations.state("openbb") == "needs_setup"
        assert (await client.patch(SWITCH, json={"revision": 1, "enabled": False})).is_success
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    fake = FakeOpenBB()
    fake.down = True
    async with connect() as client:
        client.services.overrides.transports = {"openbb": fake}
        await client.patch(SWITCH, json={"revision": 2, "enabled": True})
        assert client.services.integrations.state("openbb") == "needs_setup"
        fake.down = False
        await client.services.integrations.check()
        assert client.services.integrations.state("openbb") == "live"
        tried = (await client.post(f"{SWITCH}/test", json={})).json()
        assert tried["ok"] and "4.01%" in tried["detail"]
        fake.no_key = True
        tried = (await client.post(f"{SWITCH}/test", json={})).json()
        assert not tried["ok"] and "FRED_API_KEY" in tried["detail"]


async def test_an_agpl_service_is_refused() -> None:
    old = FakeOpenBB()
    old.licence = "AGPLv3"
    with pytest.raises(OpenBBError, match="not OpenBB 5"):
        await client_of(old).verify()
    yahoo = FakeOpenBB()
    yahoo.providers = ["fred", "yfinance"]
    with pytest.raises(OpenBBError, match="openbb-yfinance"):
        await client_of(yahoo).verify()
    with pytest.raises(OpenBBError, match="password"):
        await client_of(FakeOpenBB(), key="wrong").verify()
    gone = FakeOpenBB()
    gone.down = True
    with pytest.raises(NoAnswer):
        await client_of(gone).verify()


async def test_a_corrected_value_is_kept_beside_the_first(database_url: str) -> None:
    engine = create_engine(database_url)
    await migrate(engine)
    store = MacroStore(create_sessions(engine))
    day = date(2026, 12, 1)
    first, second = Point(day, 100.0), Point(day + timedelta(days=1), 101.0)
    assert await store.save("CPIAUCSL", [first, second]) == 2
    assert await store.save("CPIAUCSL", [first, second]) == 0
    assert await store.save("CPIAUCSL", [Point(day, 100.4), second]) == 1
    read = await store.read("CPIAUCSL")
    assert (read.points, read.corrected) == ([Point(day, 100.4), second], 1)
    assert (await store.read("CPIAUCSL", second.day)).points == [second]
    await engine.dispose()


def test_it_is_planned_four_times_a_day() -> None:
    (job,) = plan(datetime(2026, 12, 21, 13, 59, tzinfo=UTC))
    assert job.key == "macro:2026-12-21T12:00Z"
