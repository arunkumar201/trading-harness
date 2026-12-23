"""The bus inside one process, for tests. It forgets everything when the process ends."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from itertools import count
from typing import Any

from harness.events import EventEnvelope

from harness_api.bus.interface import DeadLetter, Message, Topic


@dataclass
class _Reader:
    """How far one consumer of one topic got."""

    next: int = 0
    pending: dict[str, tuple[float, Message]] = field(default_factory=dict)


class MemoryBus:
    def __init__(self) -> None:
        self._messages: dict[Topic, list[tuple[str, bytes]]] = {}
        self._readers: dict[tuple[Topic, str], _Reader] = {}
        self._dead: dict[Topic, list[DeadLetter]] = {}
        self._ids = count(1)
        self._news = asyncio.Event()

    async def publish(self, topic: Topic, event: EventEnvelope[Any]) -> None:
        self._add(topic, event.model_dump_json().encode())

    def _add(self, topic: Topic, data: bytes) -> None:
        self._messages.setdefault(topic, []).append((f"{next(self._ids)}-0", data))
        self._news.set()

    async def join(self, topic: Topic, consumer: str) -> None:
        self._readers.setdefault((topic, consumer), _Reader())

    async def read(self, topic: Topic, consumer: str, member: str, wait: float) -> Message | None:
        reader = self._readers[topic, consumer]
        deadline = time.monotonic() + wait
        while reader.next >= len(messages := self._messages.get(topic, [])):
            self._news.clear()
            try:
                async with asyncio.timeout(deadline - time.monotonic()):
                    await self._news.wait()
            except TimeoutError:
                return None
        id_, data = messages[reader.next]
        reader.next += 1
        return self._hand_out(reader, Message(id_, data, tries=1))

    async def claim(self, topic: Topic, consumer: str, member: str, idle: float) -> Message | None:
        reader = self._readers[topic, consumer]
        for since, message in reader.pending.values():
            if time.monotonic() - since >= idle:
                return self._hand_out(reader, Message(message.id, message.data, message.tries + 1))
        return None

    @staticmethod
    def _hand_out(reader: _Reader, message: Message) -> Message:
        reader.pending[message.id] = (time.monotonic(), message)
        return message

    async def uncount(self, topic: Topic, consumer: str, member: str, message: Message) -> None:
        reader = self._readers[topic, consumer]
        if message.id in reader.pending:
            self._hand_out(reader, Message(message.id, message.data, message.tries - 1))

    async def ack(self, topic: Topic, consumer: str, message: Message) -> None:
        self._readers[topic, consumer].pending.pop(message.id, None)

    async def bury(self, topic: Topic, consumer: str, message: Message, error: str) -> None:
        letter = DeadLetter(f"{next(self._ids)}-0", message.data, consumer, message.tries, error)
        self._dead.setdefault(topic, []).append(letter)
        await self.ack(topic, consumer, message)

    async def dead(self, topic: Topic) -> list[DeadLetter]:
        return list(self._dead.get(topic, []))

    async def replay(self, topic: Topic, letter: DeadLetter) -> None:
        self._dead[topic].remove(letter)
        self._add(topic, letter.data)

    async def close(self) -> None:
        pass
