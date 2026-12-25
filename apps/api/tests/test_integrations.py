"""The switches: what turning one on and off does in every process, and who may do it."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from collections.abc import Iterator, Mapping
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from api_support import Client, Connect, FakeWorldMonitor, ScriptedModel, Step, database_down, until
from fastapi import APIRouter
from fastapi.routing import iter_route_contexts
from harness.tools import Health, Tool, ToolError, ToolInput, ToolResult
from harness_api.auth.roles import RoleCheck
from harness_api.integrations.catalogue import catalogue
from harness_api.integrations.routes import OnlyWhileOn, while_on
from harness_api.integrations.spec import (
    AnySpec,
    EnvValue,
    IntegrationJob,
    IntegrationSettings,
    IntegrationSpec,
    NoSettings,
)
from harness_api.integrations.switches import Switches
from harness_api.routes import VIEWER
from harness_api.services import Services
from harness_api.settings import Settings
from harness_api.worker.queue import JobStatus, NewJob
from harness_api.worker.runner import JobRunner, Run
from job_support import MakeQueue, ended
from pydantic import Field

URL = "/api/v1/integrations"
WM = "worldmonitor"
KEY = "wm-key-that-nobody-may-see"


async def one(client: Client, integration: str = WM) -> dict[str, Any]:
    found = (await client.get(URL)).json()["integrations"]
    (view,) = [item for item in found if item["id"] == integration]
    return cast(dict[str, Any], view)


async def turn(client: Client, on: bool, integration: str = WM) -> dict[str, Any]:
    revision = (await one(client, integration))["revision"]
    body = {"revision": revision, "enabled": on}
    reply = await client.patch(f"{URL}/{integration}", json=body)
    assert reply.status_code == 200, reply.text
    return cast(dict[str, Any], reply.json())


async def offered(client: Client) -> set[str]:
    return {tool["name"] for tool in (await client.get("/api/v1/tools")).json()["tools"]}


# --- WorldMonitor, from end to end ----------------------------------------------------------------


async def test_what_env_set_up_is_on_until_an_admin_says_otherwise(connect: Connect) -> None:
    async with connect(worldmonitor=FakeWorldMonitor()) as client:
        view = await one(client)
        assert view["enabled"] is True and view["revision"] == 0 and view["updated_by"] is None
        assert "get_world_events" in await offered(client)
        assert (await turn(client, False))["state"] == "off"
    async with connect(worldmonitor=FakeWorldMonitor()) as client:  # .env still has it
        assert (await one(client))["enabled"] is False
        assert "get_world_events" not in await offered(client)
    async with connect() as client:
        assert (await one(client))["enabled"] is False


async def test_off_and_on_reach_tools_chat_routes_and_the_sample(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("One."), Step("Two."), Step("Three.")])
    events = "/api/v1/intelligence/events"

    def told() -> bool:
        return "get_world_events" in {tool["function"]["name"] for tool in model.bound}

    async with connect(model, FakeWorldMonitor()) as client:
        await client.ask("hello")
        assert told()
        stored = (await client.get(events)).json()
        assert stored["events"] and stored["meta"]["health"] == "ok"

        await turn(client, False)
        await client.ask("hello")
        assert not told()
        off = (await client.get(events)).json()
        assert off["events"] == stored["events"] and off["meta"]["health"] == "not_configured"
        impacts = (await client.get("/api/v1/intelligence/impacts")).json()
        assert impacts["meta"]["synthetic"] is True
        run = await client.post("/api/v1/tools/get_world_events", json={"arguments": {}})
        assert run.status_code == 400 and "Whoever runs this server can turn it on" in run.text

        view = await turn(client, True)
        # There is no worker in this test, and it needs one to be live.
        assert {one["process"]: one["state"] for one in view["processes"]} == {
            "api": "live",
            "worker": "degraded",
        }
        assert view["state"] == "degraded" and "worker" in view["detail"]
        await client.ask("hello")
        assert told()
        impacts = (await client.get("/api/v1/intelligence/impacts")).json()
        assert impacts["meta"]["synthetic"] is False


async def test_another_process_follows_without_a_restart(connect: Connect) -> None:
    async with connect(worldmonitor=FakeWorldMonitor()) as client:
        services = client.services
        worker = Switches("worker", services.sessions, services.settings, poll_seconds=0.05)
        following = asyncio.create_task(worker.run())

        async def is_on() -> bool:
            return worker.is_on(WM)

        async def is_off() -> bool:
            return not worker.is_on(WM)

        async def is_live() -> bool:
            return (await one(client))["state"] == "live"

        try:
            await until(is_on)
            await turn(client, False)
            await until(is_off)
            await turn(client, True)
            await until(is_live)
            assert worker.is_on(WM)
        finally:
            following.cancel()
            await asyncio.gather(following, return_exceptions=True)


async def test_settings_are_checked_saved_and_used(connect: Connect) -> None:
    async with connect(worldmonitor=FakeWorldMonitor(), worldmonitor_cache_seconds=30) as client:
        view = await one(client)
        assert view["settings"]["cache_seconds"] == 30  # from .env
        assert view["settings_schema"]["properties"]["cache_seconds"]["maximum"] == 3600
        for settings in ({"cache_seconds": -1}, {"cache_seconds": "x"}, {"WORLDMONITOR_URL": "x"}):
            body = {"revision": 0, "settings": settings}
            reply = await client.patch(f"{URL}/{WM}", json=body)
            assert reply.status_code == 422, reply.text
        body = {"revision": 0, "settings": {"cache_seconds": 90}}
        changed = (await client.patch(f"{URL}/{WM}", json=body)).json()
        assert changed["settings"] == view["settings"] | {"cache_seconds": 90}
        assert changed["revision"] == 1 and changed["enabled"] is True
        assert client.services.worldmonitor._events._ttl == 90

        late = await client.patch(f"{URL}/{WM}", json=body)  # someone who still sees revision 0
        assert late.status_code == 409 and late.json()["error"]["code"] == "conflict"
        assert (await client.patch(f"{URL}/nosuch", json=body)).status_code == 404


async def test_every_change_is_audited_and_no_key_gets_out(
    connect: Connect, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeWorldMonitor()
    async with connect(worldmonitor=fake, worldmonitor_api_key=KEY) as client:
        texts = [(await client.post(f"{URL}/{WM}/test", json={})).text]
        await turn(client, False)
        await turn(client, True)
        body = {"revision": 2, "settings": {"timeout_seconds": 9}}
        texts.append((await client.patch(f"{URL}/{WM}", json=body)).text)
        texts.append((await client.get(URL)).text)
        log = (await client.get("/api/v1/audit")).json()["entries"]
        actions = [row["action"] for row in log if row["action"].startswith("integration.")]
        assert actions == ["integration.settings", "integration.on", "integration.off"]
        assert {row["integration"] for row in log} == {"WorldMonitor"}
        assert fake.headers[-1]["x-worldmonitor-key"] == KEY  # so it is in use
        key = next(v for v in (await one(client))["env"] if v["name"] == "WORLDMONITOR_API_KEY")
        assert key["set"] is True and set(key) == {"name", "label", "required", "set"}
    assert KEY not in " ".join(texts) + capsys.readouterr().out


async def test_the_test_button_saves_nothing(connect: Connect) -> None:
    fake = FakeWorldMonitor("down")
    async with connect(worldmonitor=fake) as client:
        body = {"settings": {"timeout_seconds": 1}}
        failed = (await client.post(f"{URL}/{WM}/test", json=body)).json()
        assert failed["ok"] is False and failed["health"] == "down" and failed["detail"]
        fake.mode = "json"
        worked = (await client.post(f"{URL}/{WM}/test", json={})).json()
        assert worked == {"ok": True, "health": "ok", "detail": "Connected."}
        view = await one(client)
        assert view["revision"] == 0 and view["settings"]["timeout_seconds"] == 5


async def test_without_its_address_it_needs_setup_beside_real_prices(connect: Connect) -> None:
    async with connect(market_provider="bhavcopy") as client:
        view = await turn(client, True)
        assert view["processes"][0]["state"] == "needs_setup"
        assert "WORLDMONITOR_URL" in view["detail"]
        summary = (await client.get(f"{URL}/summary")).json()["integrations"]
        (shown,) = [item for item in summary if item["id"] == WM]
        assert shown == {"id": WM, "title": "WorldMonitor", "on": False, "state": "needs_setup"}
        assert "get_world_events" not in await offered(client)


async def test_without_its_address_it_shows_a_sample_beside_made_up_prices(
    connect: Connect,
) -> None:
    async with connect() as client:
        tried = (await client.post(f"{URL}/{WM}/test", json={})).json()
        assert tried["ok"] and tried["detail"].startswith("Made-up sample prices")
        view = await turn(client, True)
        assert view["processes"][0]["state"] == "degraded"
        assert "get_world_market_data" in await offered(client)
        run = await client.post(
            "/api/v1/tools/get_world_market_data", json={"arguments": {"asset_class": "gulf"}}
        )
        shown = run.json()
        assert shown["synthetic"] and [q["symbol"] for q in shown["data"]["quotes"]] == ["SMP-GULF"]
        # The headlines stay the marked sample ones, and none of them is stored as news.
        impacts = (await client.get("/api/v1/intelligence/impacts")).json()
        assert impacts["meta"]["synthetic"]
        events = (await client.get("/api/v1/intelligence/events")).json()
        assert events["events"] and events["meta"]["synthetic"]
        assert not await client.services.world_events.has_any()


async def test_a_switch_without_its_key_says_so_when_tested(connect: Connect) -> None:
    async with connect() as client:
        tried = (await client.post(f"{URL}/research_committee/test", json={})).json()
        assert not tried["ok"] and "GEMINI_API_KEY" in tried["detail"]


async def test_a_database_that_is_away_changes_nothing(connect: Connect) -> None:
    async with connect(worldmonitor=FakeWorldMonitor()) as client:
        switches = client.services.integrations
        with database_down(client.services):
            with pytest.raises(Exception, match="gone"):
                await switches.apply()
            assert switches.is_on(WM)
        never = Switches("worker", client.services.sessions, client.services.settings)
        assert not never.is_on(WM)  # it never read one


# --- any other integration ------------------------------------------------------------------------


class FakeSettings(IntegrationSettings):
    words: str = Field(default="hello", max_length=20, title="Words")


class FakeConnector:
    name = "fake"
    title = "Fake"
    closed = 0

    def __init__(self, words: str) -> None:
        self.words = words

    def tools(self) -> list[Tool]:
        return [
            Tool(name="fake_say", description="Say it", input_model=ToolInput, handler=self._say)
        ]

    async def status(self) -> tuple[Health, str]:
        return Health.OK, "Fine."

    async def _say(self, _: ToolInput) -> ToolResult:
        return ToolResult(summary=self.words, source="Fake")

    async def close(self) -> None:
        FakeConnector.closed += 1


async def _connect_fake(services: Services, settings: FakeSettings) -> FakeConnector:
    if settings.words == "refuse":
        raise ToolError("The service refused the key.")
    if settings.words == "crash":
        raise RuntimeError("secret detail")
    return FakeConnector(settings.words)


def _fake_routes() -> APIRouter:
    router = APIRouter()

    @router.get("/fake", dependencies=[VIEWER, while_on("fake")])
    async def fake() -> dict[str, bool]:
        return {"ok": True}

    return router


def add(monkeypatch: pytest.MonkeyPatch, spec: AnySpec) -> None:
    monkeypatch.setitem(cast(dict[str, AnySpec], catalogue()), spec.id, spec)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    FakeConnector.closed = 0
    spec = IntegrationSpec(
        id="fake",
        title="Fake",
        summary="For tests",
        category="data",
        licence="MIT",
        adds=("One tool",),
        settings=FakeSettings,
        env=(EnvValue("FAKE_KEY", "Key"),),
        connect=_connect_fake,
        router=_fake_routes,
        viewer_tools=("fake_say",),
    )
    add(monkeypatch, spec)
    return iter(())


@pytest.mark.usefixtures("fake")
async def test_one_file_adds_a_tool_a_route_and_a_key(
    connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_KEY", "fake-key-value")
    assert "fake-key-value" in Settings().secret_values()
    async with connect() as client:
        reply = await client.get("/api/v1/fake")
        assert reply.status_code == 409 and reply.json()["error"]["code"] == "integration_off"
        assert (await turn(client, True, "fake"))["state"] == "live"
        assert (await client.get("/api/v1/fake")).json() == {"ok": True}
        run = await client.post("/api/v1/tools/fake_say", json={"arguments": {}})
        assert run.json()["summary"] == "hello"

        body: dict[str, Any] = {"revision": 1, "settings": {"words": "again"}}
        await client.patch(f"{URL}/fake", json=body)
        assert FakeConnector.closed == 1  # the one with the old settings
        run = await client.post("/api/v1/tools/fake_say", json={"arguments": {}})
        assert run.json()["summary"] == "again"
        assert client.services.integrations.settings("fake", FakeSettings).words == "again"

        for words, detail in (("refuse", "refused the key"), ("crash", "could not start")):
            revision = (await one(client, "fake"))["revision"]
            body = {"revision": revision, "settings": {"words": words}}
            view = (await client.patch(f"{URL}/fake", json=body)).json()
            assert view["state"] == "error" and detail in view["detail"]
            assert "secret detail" not in str(view)
            assert (await client.get("/api/v1/fake")).status_code == 409
        assert (await client.get("/api/v1/paper/account")).status_code == 200


async def test_a_job_stops_when_its_integration_is_turned_off(make_queue: MakeQueue) -> None:
    on = {"fake": True}
    started = asyncio.Event()

    async def job(run: Run) -> None:
        started.set()
        await asyncio.sleep(60)

    queue = make_queue()
    await queue.add(NewJob("one", "fake"))
    runner = JobRunner(
        queue,
        {"fake": job},
        poll_seconds=0.02,
        first_wait=timedelta(0),
        is_on=lambda kind: on[kind],
    )
    stop = asyncio.Event()
    working = asyncio.create_task(runner.work(stop))
    try:
        await asyncio.wait_for(started.wait(), 5)
        on["fake"] = False
        assert (await ended(queue, "one")).status is JobStatus.CANCELLED
        started.clear()
        await queue.add(NewJob("two", "fake"))
        await asyncio.sleep(0.2)
        assert not started.is_set()
        on["fake"] = True
        await asyncio.wait_for(started.wait(), 5)
    finally:
        stop.set()
        working.cancel()
        await asyncio.gather(working, return_exceptions=True)


async def test_the_market_process_takes_the_prices_of_an_integration(
    connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    from harness_api.market.__main__ import Feeds

    class Feed:
        connected = True
        source = SimpleNamespace(synthetic=True)

    async def feed(env: Settings, settings: NoSettings) -> Any:
        return Feed()

    spec = IntegrationSpec(
        id="prices",
        title="Prices",
        summary="For tests",
        category="data",
        licence="MIT",
        adds=("Live prices",),
        settings=NoSettings,
        processes=("market",),
        feed=feed,
    )
    add(monkeypatch, spec)
    async with connect() as client:
        services = client.services
        feeds = Feeds(services.settings)
        market = Switches("market", services.sessions, services.settings, feeds)
        await market.apply()
        changed = market.changed
        assert feeds.first() is None

        await turn(client, True, "prices")
        await market.apply()
        await market.check()
        assert changed.is_set() and isinstance(feeds.first(), Feed)
        assert (await one(client, "prices"))["state"] == "live"

        await turn(client, False, "prices")
        await market.apply()
        assert feeds.first() is None


# --- rules for every file in catalogue/ -----------------------------------------------------------

SPECS = list(catalogue().values())
_PLAIN = {"string", "integer", "number", "boolean"}
_ROOT = Path(__file__).parents[3]


@pytest.mark.parametrize("spec", SPECS, ids=lambda spec: spec.id)
def test_the_settings_make_a_form_and_hold_no_secret(spec: AnySpec) -> None:
    for name, field in spec.settings.model_json_schema().get("properties", {}).items():
        assert field.get("title") and "default" in field, name
        assert field.get("type") in _PLAIN or (
            field.get("type") == "array" and field["items"].get("type") == "string"
        ), f"the screen can't show {name}"
        words = set(name.lower().split("_"))
        assert not words & {"key", "secret", "token", "password", "url", "host"}, (
            f"{name} belongs in .env: see EnvValue"
        )
    example = (_ROOT / ".env.example").read_text()
    for value in spec.env:
        assert f"{value.name}=" in example, f"{value.name} is not in .env.example"


@pytest.mark.parametrize("spec", SPECS, ids=lambda spec: spec.id)
def test_every_route_has_a_role_and_then_the_switch(spec: AnySpec) -> None:
    router = spec.router() if spec.router else APIRouter()
    for route in iter_route_contexts(router.routes):
        calls = [inner.call for inner in route.dependant.dependencies]  # type: ignore[union-attr]
        roles = [at for at, call in enumerate(calls) if isinstance(call, RoleCheck)]
        gates = [at for at, call in enumerate(calls) if call == OnlyWhileOn(spec.id)]
        assert roles and gates and min(roles) < min(gates), route.path


async def test_every_job_can_be_made(client: Client) -> None:
    for spec in SPECS:
        made: Mapping[str, IntegrationJob] = spec.jobs(client.services) if spec.jobs else {}
        assert all(isinstance(job, IntegrationJob) for job in made.values())


def test_the_catalogue_loads_no_ai_client() -> None:
    """``market`` and ``core`` read it too, and they may never wait for one."""
    code = (
        "import sys; from harness_api.integrations.catalogue import catalogue; catalogue();"
        "print([m for m in sys.modules if m.split('.')[0] in "
        "('langchain', 'langchain_core', 'langgraph', 'google', 'openai', 'harness_research')])"
    )
    done = subprocess.run(  # noqa: S603 - our own words
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == "[]"
