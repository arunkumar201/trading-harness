"""The event bus. The same tests run on the one in memory and on a real Redis.

uv run --all-packages pytest apps/api -k bus
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from inspect import isawaitable
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from api_support import until
from harness.events import EventEnvelope
from harness.events.examples import EXAMPLES
from harness_api.bus import Bus, Consumer, Handler, MemoryBus, Message, RedisBus
from harness_api.bus.dead import show_or_replay
from harness_api.db import AccountRow, create_engine, migrate
from prometheus_client import REGISTRY
from redis.asyncio import Redis
from redis.exceptions import OutOfMemoryError
from sqlalchemy import event as sql_event
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

Event = EventEnvelope[Any]


def make(key: str) -> Event:
    return EXAMPLES["order.accepted.v1"].model_copy(update={"event_id": uuid4(), "stream_key": key})


async def book(event: Event, session: AsyncSession) -> None:
    """The work: one new row each time it runs."""
    session.add(AccountRow(id=uuid4().hex, name=event.stream_key, created_at=event.occurred_at))


@pytest.fixture(params=["memory", pytest.param("redis", marks=pytest.mark.integration)])
async def bus(request: pytest.FixtureRequest) -> AsyncIterator[Bus]:
    made: Bus = MemoryBus()
    if request.param == "redis":
        made = RedisBus.from_url(request.getfixturevalue("redis_server").url)
    yield made
    await made.close()


@pytest.fixture
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    made = create_engine(database_url)
    await migrate(made)
    yield made
    await made.dispose()


@pytest.fixture
def booked(engine: AsyncEngine) -> Callable[[], Any]:
    async def read() -> list[str]:
        async with engine.connect() as connection:
            return sorted(await connection.scalars(select(AccountRow.name)))

    return read


@asynccontextmanager
async def running(
    bus: Bus, engine: AsyncEngine, handler: Handler = book, **options: Any
) -> AsyncIterator[asyncio.Task[None]]:
    options = {"topic": "orders", "name": "core", "timeout": 0.3, **options}
    stop = asyncio.Event()
    task = asyncio.create_task(Consumer(bus, engine, handler=handler, **options).run(stop))
    try:
        yield task
    finally:
        stop.set()
        async with asyncio.timeout(10):
            await asyncio.gather(task, return_exceptions=True)


async def becomes(read: Callable[[], Any], expected: Any, seconds: float = 10) -> None:
    async def equal() -> bool:
        value = read()
        return bool((await value if isawaitable(value) else value) == expected)

    await until(equal, seconds)


async def dead_letters(bus: Bus) -> int:
    return len(await bus.dead("orders"))


def dead_count(name: str) -> float | None:
    return REGISTRY.get_sample_value(
        "bus_dead_letters_total", {"topic": "orders", "consumer": name}
    )


async def test_every_consumer_gets_every_event_once(
    bus: Bus, engine: AsyncEngine, booked: Any
) -> None:
    await bus.publish("orders", make("before anyone listens"))
    repeated = make("twice")
    async with running(bus, engine), running(bus, engine), running(bus, engine, name="api"):
        await bus.publish("orders", repeated)
        await bus.publish("orders", repeated)
        await bus.publish("jobs", make("another topic"))
        await bus.publish("orders", make("last"))
        expected = sorted(["before anyone listens", "twice", "last"] * 2)
        await becomes(booked, expected)
        await asyncio.sleep(0.5)  # long enough to try again what was not finished
    assert await booked() == expected


async def test_a_consumer_lost_between_the_work_and_the_ack_leaves_one_effect(
    bus: Bus, engine: AsyncEngine, booked: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    await bus.publish("orders", make("a"))
    with monkeypatch.context() as patch:

        async def lost(*_: Any) -> None:
            raise asyncio.CancelledError

        patch.setattr(bus, "ack", lost)
        async with running(bus, engine) as task:
            await asyncio.wait({task}, timeout=10)
            assert task.cancelled()
    assert await booked() == ["a"]

    acked: list[Message] = []
    ack = bus.ack

    async def watched(topic: Any, consumer: str, message: Message) -> None:
        await ack(topic, consumer, message)
        acked.append(message)

    monkeypatch.setattr(bus, "ack", watched)
    async with running(bus, engine):
        await becomes(lambda: len(acked), 1)
        await asyncio.sleep(0.5)
    assert [message.tries for message in acked] == [2]  # taken over once, then finished
    assert await booked() == ["a"]


async def test_a_message_that_always_fails_is_set_aside_and_can_be_sent_again(
    bus: Bus, engine: AsyncEngine, booked: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    tries: list[str] = []
    broken = True

    async def handler(event: Event, session: AsyncSession) -> None:
        await book(event, session)  # undone when the handler fails
        if event.stream_key == "bad" and broken:
            tries.append(event.stream_key)
            raise ValueError("can't book \x1b[2J\ud800")

    name = f"core-{uuid4().hex}"
    await bus.publish("orders", make("bad"))
    await bus.publish("orders", make("good"))
    async with running(bus, engine, handler, name=name):
        await becomes(booked, ["good"])
        assert len(tries) < 5
        assert dead_count(name) == 0
        await becomes(lambda: dead_count(name), 1)
        assert len(tries) == 5
        (letter,) = await bus.dead("orders")
        assert (letter.consumer, letter.tries) == (name, 5)
        assert letter.error == "ValueError: can't book \x1b[2J?"

        assert await show_or_replay(bus, "orders", []) == 0
        shown = capsys.readouterr().out
        assert "\x1b" not in shown
        assert json.loads(shown.splitlines()[-1])["id"] == letter.id
        assert await show_or_replay(bus, "orders", ["1-1"]) == 1

        broken = False
        assert await show_or_replay(bus, "orders", [letter.id]) == 0
        await becomes(booked, ["bad", "good"])
    assert await bus.dead("orders") == []


async def test_a_message_that_stops_the_process_is_set_aside(bus: Bus, engine: AsyncEngine) -> None:
    async def handler(event: Event, session: AsyncSession) -> None:
        raise asyncio.CancelledError

    await bus.publish("orders", make("a"))
    for _ in range(5):
        async with running(bus, engine, handler, timeout=0.05) as task:
            await asyncio.wait({task}, timeout=10)
            assert task.cancelled()
    async with running(bus, engine, handler, timeout=0.05) as task:
        await becomes(lambda: dead_letters(bus), 1)
        assert not task.done()


async def test_a_handler_that_hangs_is_cut_off_and_leaves_nothing(
    bus: Bus, engine: AsyncEngine, booked: Any
) -> None:
    async def handler(event: Event, session: AsyncSession) -> None:
        await book(event, session)
        await session.flush()
        await asyncio.sleep(60)

    await bus.publish("orders", make("a"))
    async with running(bus, engine, handler, max_tries=1):
        await becomes(lambda: dead_letters(bus), 1)
    assert (await bus.dead("orders"))[0].error.startswith("TimeoutError")
    assert await booked() == []


async def test_an_unknown_event_is_skipped_and_a_broken_one_is_set_aside(
    bus: Bus, engine: AsyncEngine, booked: Any
) -> None:
    await bus.publish("orders", make("a").model_copy(update={"type": "order.accepted.v2"}))
    await bus.publish("orders", make("b").model_copy(update={"sequence": 0}))
    await bus.publish("orders", make("c"))
    async with running(bus, engine, max_tries=1):
        await becomes(booked, ["c"])
    (letter,) = await bus.dead("orders")
    assert json.loads(letter.data)["stream_key"] == "b"


async def test_a_lost_database_costs_no_tries(bus: Bus, engine: AsyncEngine, booked: Any) -> None:
    down, refused = True, 0

    def fail(*_: Any) -> None:
        nonlocal refused
        if down:
            refused += 1
            raise OperationalError("x", None, OSError("gone"))

    await bus.publish("orders", make("a"))
    sql_event.listen(engine.sync_engine, "before_cursor_execute", fail)
    async with running(bus, engine, max_tries=1):
        await becomes(lambda: refused >= 6, True)
        down = False
        await becomes(booked, ["a"])
    assert await bus.dead("orders") == []


async def test_restarts_without_a_database_cost_no_tries(
    bus: Bus, engine: AsyncEngine, booked: Any
) -> None:
    refused = 0

    def fail(*_: Any) -> None:
        nonlocal refused
        refused += 1
        raise OperationalError("x", None, OSError("gone"))

    await bus.publish("orders", make("a"))
    sql_event.listen(engine.sync_engine, "before_cursor_execute", fail)
    for _ in range(4):  # more often than the message may be tried
        before = refused
        async with running(bus, engine, max_tries=2, timeout=0.05):
            await becomes(lambda before=before: refused > before + 2, True)
    sql_event.remove(engine.sync_engine, "before_cursor_execute", fail)
    async with running(bus, engine, max_tries=2, timeout=0.05):
        await becomes(booked, ["a"])
    assert await bus.dead("orders") == []


# --- only a real Redis can show these ---------------------------------------------------------

KILLED = """
import asyncio, sys
from harness_api.bus import Consumer, RedisBus
from harness_api.db import create_engine
from test_bus import book

async def main():
    bus = RedisBus.from_url(sys.argv[1])
    async def hang(*_):
        print("reached", flush=True)
        await asyncio.sleep(60)
    async def book_then_hang(event, session):
        await book(event, session)
        await session.flush()
        await hang()
    handler = book
    if sys.argv[3] == "before the commit":
        handler = book_then_hang
    else:
        bus.ack = hang
    consumer = Consumer(bus, create_engine(sys.argv[2]), topic="orders", name="core", handler=handler, timeout=60)
    await consumer.run(asyncio.Event())

asyncio.run(main())
"""  # noqa: E501


@pytest.mark.integration
@pytest.mark.parametrize("moment", ["before the commit", "after the commit"])
async def test_a_killed_process_leaves_one_effect(
    redis_server: Any, engine: AsyncEngine, database_url: str, booked: Any, moment: str
) -> None:
    redis = Redis.from_url(redis_server.url)
    bus = RedisBus(redis)
    await bus.publish("orders", make("a"))
    process = await asyncio.create_subprocess_exec(
        *(sys.executable, "-c", KILLED, redis_server.url, database_url, moment),
        env={"PYTHONPATH": str(Path(__file__).parent)},
        stdout=subprocess.PIPE,
    )
    assert process.stdout is not None
    async with asyncio.timeout(60):
        while (line := await process.stdout.readline()) != b"reached\n":
            assert line, "it ended too early"  # any other line is its log
    process.kill()
    await process.wait()
    assert await booked() == ([] if moment == "before the commit" else ["a"])

    async with running(bus, engine):
        await bus.publish("orders", make("b"))
        await becomes(booked, ["a", "b"])
        await becomes(lambda: pending(redis), 0)
    assert await booked() == ["a", "b"]
    await bus.close()


async def pending(redis: Redis) -> int:
    waiting: Any = await redis.xpending("harness:bus:orders", "core")
    return int(waiting["pending"])


@pytest.mark.integration
@pytest.mark.parametrize("data_lost", [False, True])
async def test_consumers_reconnect_after_redis_restarts(
    redis_server: Any, engine: AsyncEngine, booked: Any, data_lost: bool
) -> None:
    bus = RedisBus.from_url(redis_server.url)
    async with running(bus, engine) as task:
        await bus.publish("orders", make("a"))
        await becomes(booked, ["a"])
        if data_lost:  # the consumer group is gone too
            await asyncio.to_thread(redis_server.command, "flushall")
        await asyncio.to_thread(redis_server.stop)
        await asyncio.sleep(1)
        assert not task.done()
        await asyncio.to_thread(redis_server.start)
        await asyncio.to_thread(redis_server.wait)
        await bus.publish("orders", make("b"))
        await becomes(booked, ["a", "b"], seconds=30)
    await bus.close()


@pytest.mark.integration
async def test_a_full_store_refuses_new_messages_and_keeps_the_old(redis_server: Any) -> None:
    redis = Redis.from_url(redis_server.url)
    bus = RedisBus(redis)
    await bus.publish("orders", make("a"))
    before = await redis.xrange("harness:bus:orders")
    try:
        await redis.config_set("maxmemory", 1)
        with pytest.raises(OutOfMemoryError, match="maxmemory"):
            await bus.publish("orders", make("b"))
        assert await redis.xrange("harness:bus:orders") == before
        await asyncio.to_thread(redis_server.stop)
        await asyncio.to_thread(redis_server.start)
        await asyncio.to_thread(redis_server.wait)
        assert await redis.xrange("harness:bus:orders") == before
    finally:
        await redis.config_set("maxmemory", 0)
    await bus.publish("orders", make("b"))
    assert await redis.xlen("harness:bus:orders") == 2
    await bus.close()


@pytest.mark.integration
async def test_a_consumer_that_fell_behind_loses_nothing(
    redis_server: Any, engine: AsyncEngine, booked: Any
) -> None:
    redis = Redis.from_url(redis_server.url)
    small = RedisBus(redis, keep=10)
    await small.join("orders", "core")
    names = sorted(f"{number:03}" for number in range(250))
    for name in names:
        await small.publish("orders", make(name))
    async with running(small, engine, timeout=15):
        await becomes(booked, names, seconds=60)
    await small.publish("orders", make("last"))
    assert await redis.xlen("harness:bus:orders") < 250  # finished ones may go
    await small.close()


@pytest.mark.integration
async def test_trimming_waits_for_the_slowest_consumer(redis_server: Any) -> None:
    """Also for a message that is handed out and not finished, however long ago."""
    redis = Redis.from_url(redis_server.url)
    small, stream = RedisBus(redis, keep=10), "harness:bus:orders"

    async def take_all(consumer: str) -> list[Any]:
        got = []
        while (message := await small.read("orders", consumer, "one", 0)) is not None:
            got.append(message)
        return got

    for consumer in ("quick", "slow"):
        await small.join("orders", consumer)
    for number in range(300):
        await small.publish("orders", make(f"{number:03}"))
    for message in await take_all("quick"):
        await small.ack("orders", "quick", message)
    held = await take_all("slow")
    for message in held[1:]:
        await small.ack("orders", "slow", message)
    await small.publish("orders", make("next"))
    assert await redis.xlen(stream) == 301
    await small.ack("orders", "slow", held[0])
    await small.publish("orders", make("last"))
    assert 10 <= await redis.xlen(stream) < 120  # Redis drops whole blocks of 100
    assert (
        [m.data for m in await take_all("slow")] == [m.data for m in await take_all("quick")] != []
    )
    await small.close()


@pytest.mark.integration
async def test_two_copies_with_one_message_do_the_work_once(
    redis_server: Any, postgres_server: str
) -> None:
    """On PostgreSQL both can be inside the work at once. The second waits for the first."""
    engine = create_engine(postgres_server)
    async with engine.begin() as connection:
        await connection.exec_driver_sql("DROP SCHEMA public CASCADE")
        await connection.exec_driver_sql("CREATE SCHEMA public")
    await migrate(engine)
    started = 0

    async def slow(event: Event, session: AsyncSession) -> None:
        nonlocal started
        started += 1
        await book(event, session)
        await asyncio.sleep(0.5)

    redis = Redis.from_url(redis_server.url)
    bus = RedisBus(redis)
    await bus.join("orders", "core")
    event = make("a")
    await bus.publish("orders", event)
    await bus.publish("orders", event)
    async with running(bus, engine, slow, timeout=5), running(bus, engine, slow, timeout=5):
        await becomes(lambda: pending(redis), 2)
        await becomes(lambda: pending(redis), 0)
    async with engine.connect() as connection:
        assert list(await connection.scalars(select(AccountRow.name))) == ["a"]
    assert started == 1
    await engine.dispose()
    await bus.close()
