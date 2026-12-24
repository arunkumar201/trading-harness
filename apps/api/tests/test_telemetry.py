"""One trace id through logs, events, research runs and spans.

uv run --all-packages pytest apps/api -k telemetry
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
import structlog
from api_support import Client, Connect, read_events, until
from core_support import SECRET
from harness.events import EventEnvelope
from harness.events.examples import EXAMPLES
from harness_api.bus import Consumer, MemoryBus, RedisBus
from harness_api.context import caller
from harness_api.core.commands import CancelOrder, CommandLoop, Refresh, Request, Sender
from harness_api.db import AuditRow, DomainEventRow, create_engine, migrate
from harness_api.http import ApiError
from harness_api.settings import Settings
from harness_api.telemetry import configure_logging, configure_tracing, trace_id, traced
from harness_api.telemetry.trace import otel_trace_id, use_processor
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy import select

SCRIPT = Path(__file__).parents[3] / "scripts/trace.sh"
CHAT = "/api/v1/chat"
DRAFTS = "/api/v1/paper/drafts"


def make(trace: str) -> EventEnvelope[Any]:
    return EXAMPLES["order.accepted.v1"].model_copy(update={"event_id": uuid4(), "trace_id": trace})


def lines(output: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in output.splitlines() if line.startswith("{")]


def draft_in(reply: httpx.Response) -> dict[str, Any]:
    ended = [data["result"]["data"] for name, data in read_events(reply.text) if name == "tool_end"]
    assert ended, reply.text
    return dict(ended[0]["draft"])


def print_trace(*arguments: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - our own script
        [SCRIPT, *arguments], capture_output=True, text=True, timeout=30
    )


@pytest.fixture
def spans() -> Iterator[InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    yield exporter
    configure_tracing("test", None)


def test_a_log_line_has_the_shared_fields_and_no_secret(
    capfd: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO", ["s3cret-value"], "core")
    with traced("work", "trace-0001"):
        structlog.get_logger().info(
            "called",
            headers={"Authorization": "Bearer abc", "X-Api-Key": "k-1", "Set-Cookie": "id=7"},
            password="hunter2",
            tokens=12,
            text="with s3cret-value inside",
            error=ValueError("s3cret-value"),
        )
        logging.getLogger("a.package").warning("plain", extra={"run": "r1"})
    logged = capfd.readouterr()
    called, plain = lines(logged.out + logged.err)
    assert list(called)[:5] == ["ts", "level", "event", "process", "trace_id"]
    assert (called["process"], called["trace_id"]) == ("core", "trace-0001")
    assert set(called["headers"].values()) == {"***"} and called["password"] == "***"
    assert called["tokens"] == 12
    assert (called["text"], called["error"]) == ("with *** inside", "***")
    assert (plain["process"], plain["trace_id"], plain["run"]) == ("core", "trace-0001", "r1")


def test_a_trace_ends_with_its_work() -> None:
    assert trace_id() == ""
    with traced("tick"):
        first = trace_id()
        with traced("other", "not a usable id"):
            assert trace_id() not in ("", first, "not a usable id")
        assert trace_id() == first
    assert trace_id() == ""


async def test_a_consumer_works_in_the_trace_of_each_event(
    database_url: str, capfd: pytest.CaptureFixture[str]
) -> None:
    configure_logging("INFO", [], "core")
    engine = create_engine(database_url)
    await migrate(engine)
    seen: list[tuple[str, str]] = []

    async def handler(event: EventEnvelope[Any], _: Any) -> None:
        seen.append((trace_id(), caller().kind))
        if event.trace_id == "trace-bad":
            raise RuntimeError("no")

    bus, stop = MemoryBus(), asyncio.Event()
    for trace in ("trace-0001", "trace-bad", "trace-0002"):
        await bus.publish("orders", make(trace))
    consumer = Consumer(bus, engine, topic="orders", name="core", handler=handler, max_tries=1)
    task = asyncio.create_task(consumer.run(stop))

    async def done() -> bool:
        return len(seen) == 3

    await until(done)
    stop.set()
    await task
    await engine.dispose()
    assert seen == [(t, "system") for t in ("trace-0001", "trace-bad", "trace-0002")]
    logged = {line["trace_id"]: line["event"] for line in lines(capfd.readouterr().out)}
    assert logged == {
        "trace-0001": "bus_event_handled",
        "trace-bad": "bus_dead_letter",
        "trace-0002": "bus_event_handled",
    }


@pytest.fixture
def on_postgres(postgres_server: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Name it before ``connect``: core needs PostgreSQL, and the API has to use the same one."""
    monkeypatch.setenv("TEST_DATABASE_URL", postgres_server)


@pytest.mark.integration
async def test_a_chat_message_and_its_order_show_one_trace_id_in_two_processes(
    on_postgres: None,
    connect: Connect,
    redis_server: Any,
    database_url: str,
    tmp_path: Path,
    unused_tcp_port: int,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The real core, as its own process, with a real database and bus."""
    seen: list[str] = []

    async def handler(event: EventEnvelope[Any], _: Any) -> None:
        seen.append(event.trace_id)

    core_log, api_log = tmp_path / "core.log", tmp_path / "api.log"
    core_url, stop = f"http://127.0.0.1:{unused_tcp_port}", asyncio.Event()
    async with connect(core_url=core_url, core_secret=SECRET) as client:
        with core_log.open("w") as output:
            core = subprocess.Popen(  # noqa: S603, ASYNC220 - our own file
                [sys.executable, Path(__file__).with_name("sample_core.py")],
                env=os.environ
                | {
                    "DATABASE_URL": database_url,
                    "REDIS_URL": redis_server.url,
                    "CORE_SECRET": SECRET,
                    "CORE_PORT": str(unused_tcp_port),
                },
                cwd=tmp_path,
                stdout=output,
                stderr=output,
            )
        bus = RedisBus.from_url(redis_server.url)
        reading = Consumer(
            bus, client.services.engine, topic="orders", name="test", handler=handler
        )
        task = asyncio.create_task(reading.run(stop))
        try:
            async with httpx.AsyncClient(base_url=core_url) as port:

                async def ready() -> bool:
                    assert core.poll() is None, core_log.read_text()
                    try:
                        return (await port.get("/readyz")).status_code == 200
                    except httpx.TransportError:
                        return False

                await until(ready, 60)
            asked = await client.post(CHAT, json={"message": "/buy ZELQORA 2"})
            trace = asked.headers["x-request-id"]
            draft = draft_in(asked)
            confirmed = await client.post(
                f"{DRAFTS}/{draft['id']}/confirm", json={"draft_hash": draft["draft_hash"]}
            )
            assert confirmed.status_code == 200, confirmed.text
            assert confirmed.headers["x-request-id"] != trace  # a request keeps its own id

            async def published() -> bool:
                return bool(seen)

            await until(published, 30)
        finally:
            stop.set()
            core.terminate()
            await asyncio.to_thread(core.wait, 30)
            await task
            await bus.close()
    api_log.write_text(capfd.readouterr().out)

    assert set(seen) == {trace}
    printed = print_trace(trace, core_log, api_log)
    assert printed.returncode == 0, printed.stderr
    found = lines(printed.stdout)
    assert {line["trace_id"] for line in found} == {trace}
    assert [(line["process"], line["event"]) for line in found if line["process"] == "core"] == [
        ("core", "command_done")
    ]
    order = next(line for line in found if line["process"] == "core")
    assert (order["command"], order["order"]) == ("ConfirmDraft", confirmed.json()["id"])
    assert {line["event"] for line in found if line["process"] == "api"} >= {
        "order_drafted",
        "request",
        "draft_confirmed",
    }
    assert [line["ts"] for line in found] == sorted(line["ts"] for line in found)


async def test_a_confirm_goes_on_with_the_trace_of_its_draft(
    client: Client, capfd: pytest.CaptureFixture[str]
) -> None:
    asked = await client.post(
        CHAT, json={"message": "/buy ZELQORA 2"}, headers={"X-Request-ID": "trace-chat"}
    )
    draft = draft_in(asked)
    address, body = f"{DRAFTS}/{draft['id']}/confirm", {"draft_hash": draft["draft_hash"]}
    ours = {"X-Request-ID": "trace-press"}
    confirmed = await client.post(address, json=body, headers=ours)
    assert confirmed.headers["x-request-id"] == "trace-press"
    async with client.services.sessions() as session:
        saved = (
            await session.execute(
                select(AuditRow.trace_id).where(AuditRow.action == "draft.confirm")
            )
        ).scalars()
        assert list(saved) == ["trace-chat"]
        placed = select(DomainEventRow.trace_id).where(DomainEventRow.type.startswith("Order"))
        assert set((await session.scalars(placed)).all()) == {"trace-chat"}
    # From the press to the chat message, for whoever has only the id of the press.
    logged = [line for line in lines(capfd.readouterr().out) if line.get("draft") == draft["id"]]
    assert [(line["event"], line["trace_id"], line.get("continues")) for line in logged] == [
        ("order_drafted", "trace-chat", None),
        ("draft_confirm", "trace-press", "trace-chat"),
        ("draft_confirmed", "trace-chat", None),
    ]
    missing = await client.post(f"{DRAFTS}/{'0' * 32}/confirm", json=body, headers=ours)
    assert (missing.status_code, missing.headers["x-request-id"]) == (404, "trace-press")


async def test_core_logs_one_line_for_each_command_in_the_senders_trace(
    capfd: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO", [], "core")

    async def handle(given: Any) -> None:
        if isinstance(given, Request) and given.command == CancelOrder(order_id="gone"):
            raise ApiError(404, "not_found", "There is no paper order with that id.")

    loop = CommandLoop(handle, lambda: True)
    working = asyncio.create_task(loop.run())

    async def send(command: Any, trace: str) -> None:
        await loop.submit(Request(command=command, sender=Sender(kind="local", trace_id=trace)))

    await send(CancelOrder(order_id="here"), "trace-0001")
    with pytest.raises(ApiError):
        await send(CancelOrder(order_id="gone"), "trace-0002")
    await send(Refresh(), "trace-0003")  # core's own, every few seconds
    await loop.submit("a price")
    loop.stop()
    await working
    assert [
        (line["trace_id"], line["event"], line["command"], line.get("error"))
        for line in lines(capfd.readouterr().out)
    ] == [
        ("trace-0001", "command_done", "CancelOrder", None),
        ("trace-0002", "command_refused", "CancelOrder", "not_found"),
    ]


async def test_a_research_run_keeps_the_trace_of_its_request(
    connect: Connect, capfd: pytest.CaptureFixture[str]
) -> None:
    async with connect(research_in_api=False) as client:
        reply = await client.post(
            "/api/v1/tools/start_research",
            json={"arguments": {"symbol": "ZELQORA"}},
            headers={"X-Request-ID": "trace-0001"},
        )
        assert reply.status_code == 200, reply.text
        research = client.services.research
        assert await research.service.run_one("worker")
        run = await research.store.get(reply.json()["data"]["run_id"])
        assert run is not None and run.state["trace_id"] == "trace-0001"  # after its last save
    logged = capfd.readouterr()
    ended = next(line for line in lines(logged.err) if line["event"] == "research_ended")
    assert (ended["trace_id"], ended["run"]) == ("trace-0001", run.id)


async def test_the_viewer_gets_one_trace_and_no_text_from_errors(
    client: Client, spans: InMemorySpanExporter, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The first error makes the test client build a second app, which turns tracing off.
    await client.get("/api/v1/nothing-here")
    use_processor("api", SimpleSpanProcessor(spans))

    async def broken(*_: Any, **__: Any) -> Any:
        raise RuntimeError("password is hunter2")

    monkeypatch.setattr(client.services.conversations, "list_recent", broken)
    ours = uuid4().hex
    await client.get("/api/v1/chat/conversations", headers={"X-Request-ID": ours})
    await client.get("/healthz")
    with pytest.raises(RuntimeError), traced("core reads orders", ours):
        raise RuntimeError("password is hunter2")

    request, consumer = spans.get_finished_spans()
    assert request.name == "GET /api/v1/chat/conversations"
    assert not request.status.is_ok and not consumer.status.is_ok
    for span in (request, consumer):
        assert span.context is not None and f"{span.context.trace_id:032x}" == ours
        assert "hunter2" not in span.to_json()


def test_an_id_from_outside_gets_the_same_number_in_every_process() -> None:
    assert otel_trace_id("trace-0001") == otel_trace_id("trace-0001") != otel_trace_id("trace-0002")
    assert otel_trace_id("0" * 32) != 0  # OpenTelemetry's sign for no trace


def test_the_viewer_can_be_away(capfd: pytest.CaptureFixture[str]) -> None:
    configure_tracing("test", "http://127.0.0.1:9")
    try:
        with traced("work", "trace-0001"):
            assert trace_id() == "trace-0001"
    finally:
        configure_tracing("test", None)
    with pytest.raises(ValueError, match="OTEL_EXPORTER_OTLP_ENDPOINT must start with"):
        Settings(otel_exporter_otlp_endpoint="jaeger:4318")


def test_the_script_sorts_across_files_and_finds_only_the_trace(tmp_path: Path) -> None:
    one, two = tmp_path / "one.log", tmp_path / "two.log"
    line = '{{"ts":"2026-12-23T06:00:0{}Z","event":"{}","trace_id":"{}"}}\n'
    one.write_text(
        line.format(3, "c", "trace-0001") + line.format(1, "a", "trace-0001") + "not json\n"
    )
    two.write_text(line.format(2, "b", "trace-0001") + line.format(2, "x", "trace-00012"))
    assert [found["event"] for found in lines(print_trace("trace-0001", one, two).stdout)] == [
        *("a", "b", "c")
    ]
    missing = print_trace("trace-9999", one)
    assert (missing.returncode, missing.stdout) == (1, "")
    assert "No log line has this trace id." in missing.stderr
    assert print_trace("trace.*|x", one).returncode == 1
