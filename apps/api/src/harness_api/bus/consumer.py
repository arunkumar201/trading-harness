"""Reads one topic and does the work of each event once."""

from __future__ import annotations

import asyncio
import os
import socket
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import orjson
import structlog
from harness.events import EventEnvelope, UnknownEventError, parse
from opentelemetry.trace import StatusCode
from prometheus_client import Counter
from redis.exceptions import RedisError
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from harness_api.bus.interface import Bus, Message, Topic
from harness_api.context import Caller, acting_as
from harness_api.db import ProcessedEventRow, create_sessions, is_up
from harness_api.telemetry import traced

log = structlog.get_logger("harness_api.bus")

DEAD_LETTERS = Counter(
    "bus_dead_letters_total", "Messages a consumer gave up on", ["topic", "consumer"]
)

Handler = Callable[[EventEnvelope[Any], AsyncSession], Awaitable[None]]
"""Does the work in the session it gets and doesn't commit. Anything it does outside that session,
such as a call to another service, can happen more than once."""

_WAIT = 1.0  # for a new message, and so also how long a stop can take when it is quiet
_FIRST_PAUSE, _LONGEST_PAUSE = 0.25, 5.0
_ERROR_LENGTH = 1000


class Consumer:
    """One reader of a topic. Start more with the same ``name`` to share the work.

    A message that fails is tried again after ``timeout`` seconds, while the ones behind it go on.
    So events can arrive out of order: compare ``sequence`` where the order matters.
    """

    def __init__(
        self,
        bus: Bus,
        engine: AsyncEngine,
        *,
        topic: Topic,
        name: str,
        handler: Handler,
        timeout: float = 15.0,  # less than the 20 seconds that a process gets to stop
        max_tries: int = 5,
    ) -> None:
        self._bus = bus
        self._engine = engine
        self._sessions = create_sessions(engine)
        self._topic: Topic = topic
        self._name = name
        self._member = f"{socket.gethostname()}-{os.getpid()}"
        self._handler = handler
        self._timeout = timeout
        self._max_tries = max_tries
        self._log = log.bind(topic=topic, consumer=name)
        self._dead_letters = DEAD_LETTERS.labels(topic, name)  # shows 0 before the first one

    async def run(self, stop: asyncio.Event) -> None:
        """Until ``stop`` is set. Finishes the message in hand first, and outlives lost servers."""
        pause = _FIRST_PAUSE
        while not stop.is_set():
            try:
                await self._bus.join(self._topic, self._name)
                while not stop.is_set():
                    await self._step(stop)
                    pause = _FIRST_PAUSE
            except (RedisError, OSError) as error:
                self._log.warning("bus_unavailable", error=type(error).__name__)
                await _sleep(pause, stop)
                pause = min(pause * 2, _LONGEST_PAUSE)

    async def _step(self, stop: asyncio.Event) -> None:
        """One old message and one new one, so neither kind holds up the other."""
        where = (self._topic, self._name, self._member)
        old = await self._bus.claim(*where, idle=self._timeout)
        if old is not None:
            await self._handle(old, stop)
        if stop.is_set():
            return
        new = await self._bus.read(*where, wait=0 if old else _WAIT)
        if new is not None:
            await self._handle(new, stop)

    async def _handle(self, message: Message, stop: asyncio.Event) -> None:
        """The work, and all that is logged about it, in the sender's trace."""
        with traced(f"{self._name} reads {self._topic}", _trace_id(message)) as span:
            if not await self._deliver(message, stop):
                span.set_status(StatusCode.ERROR)

    async def _deliver(self, message: Message, stop: asyncio.Event) -> bool:
        """False when the work was not done this time."""
        if message.tries > self._max_tries and await is_up(self._engine):
            # Nobody lived to report the last try, so the message may be what stops the process.
            await self._bury(message, "The consumer stopped during the last try")
            return False
        pause, waiting = _FIRST_PAUSE, False
        while True:
            try:
                async with asyncio.timeout(self._timeout):
                    await self._once(message)
                break
            except Exception as error:
                if await is_up(self._engine):
                    await self._failed(message, error)
                    return False
            # Not the message's fault, so this doesn't count as a try. Say so at once: this process
            # may be stopped before the database is back.
            if not waiting:
                await self._bus.uncount(self._topic, self._name, self._member, message)
                waiting = True
            self._log.warning("bus_waits_for_database", message=message.id)
            await _sleep(pause, stop)
            pause = min(pause * 2, _LONGEST_PAUSE)
            if stop.is_set():
                return False  # it stays pending, for the next consumer
        await self._bus.ack(self._topic, self._name, message)
        return True

    async def _once(self, message: Message) -> None:
        try:
            event = parse(message.data)
        except UnknownEventError as error:
            # A newer sender. It sends the version we know as well (docs/events/README.md).
            self._log.info("bus_event_unknown", type=str(error))
            return
        with acting_as(Caller(organisation_id=event.organisation_id, trace_id=event.trace_id)):
            await self._work(event)

    async def _work(self, event: EventEnvelope[Any]) -> None:
        async with self._sessions.begin() as session:
            try:
                await session.execute(
                    insert(ProcessedEventRow).values(
                        consumer=self._name,
                        event_id=str(event.event_id),
                        processed_at=datetime.now(UTC),
                    )
                )
            except IntegrityError:
                await session.rollback()
                self._log.info("bus_repeat_skipped", event_id=str(event.event_id))
                return
            await self._handler(event, session)
        self._log.info("bus_event_handled", type=event.type, event_id=str(event.event_id))

    async def _failed(self, message: Message, error: Exception) -> None:
        text = f"{type(error).__name__}: {error}"[:_ERROR_LENGTH]
        text = text.encode(errors="replace").decode()  # it may quote broken text from outside
        if message.tries >= self._max_tries:
            await self._bury(message, text)
        else:
            self._log.warning("bus_try_failed", message=message.id, tries=message.tries, error=text)

    async def _bury(self, message: Message, error: str) -> None:
        await self._bus.bury(self._topic, self._name, message, error)
        self._dead_letters.inc()
        self._log.error("bus_dead_letter", message=message.id, tries=message.tries, error=error)


def _trace_id(message: Message) -> str:
    """Read apart from the event, so a message that can't be parsed keeps its trace too."""
    try:
        return str(orjson.loads(message.data)["trace_id"])
    except (ValueError, KeyError, TypeError):
        return ""


async def _sleep(seconds: float, stop: asyncio.Event) -> None:
    try:
        async with asyncio.timeout(seconds):
            await stop.wait()
    except TimeoutError:
        pass
