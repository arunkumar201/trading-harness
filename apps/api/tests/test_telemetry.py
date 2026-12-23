"""One trace id through logs, events, research runs and spans.

uv run --all-packages pytest apps/api -k telemetry
"""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
import structlog
from api_support import Client, Connect, until
from harness.events import EventEnvelope
from harness.events.examples import EXAMPLES
from harness_api.bus import Consumer, MemoryBus, RedisBus
from harness_api.context import caller
from harness_api.db import create_engine, migrate
from harness_api.drafts import Drafts
from harness_api.settings import Settings
from harness_api.telemetry import configure_logging, configure_tracing, trace_id, traced
from harness_api.telemetry.trace import otel_trace_id, use_processor
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

SCRIPT = Path(__file__).parents[3] / "scripts/trace.sh"
CHAT = "/api/v1/chat"


def make(trace: str) -> EventEnvelope[Any]:
    return EXAMPLES["order.accepted.v1"].model_copy(update={"event_id": uuid4(), "trace_id": trace})


def lines(output: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in output.splitlines() if line.startswith("{")]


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


CORE = """
import sys
from harness_api.bus import Consumer, RedisBus
from harness_api.db import create_engine
from harness_api.runtime import run
from harness_api.settings import Settings

async def book(event, session):
    pass

async def work(process):
    bus = RedisBus.from_url(sys.argv[1])
    engine = create_engine(process.settings.database_url.get_secret_value())
    process.ready()
    await Consumer(bus, engine, topic="orders", name="core", handler=book).run(process.stop)

run("core", work, Settings(), int(sys.argv[2]))
"""


@pytest.mark.integration
async def test_a_chat_message_shows_one_trace_id_in_two_processes(
    connect: Connect,
    redis_server: Any,
    database_url: str,
    tmp_path: Path,
    unused_tcp_port: int,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The bus is real and so is the second process. The API doesn't publish yet (issue #51)."""
    bus = RedisBus.from_url(redis_server.url)
    create = Drafts.create

    async def create_and_publish(self: Drafts, draft: dict[str, Any]) -> dict[str, Any]:
        made = await create(self, draft)
        await bus.publish("orders", make(trace_id()))
        return made

    monkeypatch.setattr(Drafts, "create", create_and_publish)
    core_log, api_log = tmp_path / "core.log", tmp_path / "api.log"
    async with connect() as client:
        with core_log.open("w") as output:
            core = subprocess.Popen(  # noqa: S603, ASYNC220 - our own command
                [sys.executable, "-c", CORE, redis_server.url, str(unused_tcp_port)],
                env={"DATABASE_URL": database_url},
                stdout=output,
                stderr=output,
            )
        try:
            reply = await client.post(CHAT, json={"message": "/buy ZELQORA 2"})
            assert '"draft"' in reply.text, reply.text
            trace = reply.headers["x-request-id"]

            async def handled() -> bool:
                assert core.poll() is None, core_log.read_text()
                return "bus_event_handled" in core_log.read_text()

            await until(handled, 60)
        finally:
            core.terminate()
            await asyncio.to_thread(core.wait, 30)
            await bus.close()
    api_log.write_text(capfd.readouterr().out)

    printed = print_trace(trace, core_log, api_log)
    assert printed.returncode == 0, printed.stderr
    found = lines(printed.stdout)
    assert {line["trace_id"] for line in found} == {trace}
    assert {(line["process"], line["event"]) for line in found} >= {
        ("api", "order_drafted"),
        ("api", "request"),
        ("core", "bus_event_handled"),
    }
    assert [line["ts"] for line in found] == sorted(line["ts"] for line in found)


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
