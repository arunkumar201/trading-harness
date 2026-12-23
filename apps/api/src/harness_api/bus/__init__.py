"""Events between processes: a crash or a repeat never loses one, and never does its work twice.

A sender publishes to a topic. Each kind of process reads a topic as one consumer, and its copies
share the work::

    await bus.publish("orders", event)

    async def book(event: EventEnvelope[Any], session: AsyncSession) -> None: ...

    await Consumer(bus, engine, topic="orders", name="core", handler=book).run(process.stop)

``RedisBus`` is the real one and ``MemoryBus`` is for tests. Quotes don't belong here: only the
newest one matters, and this path keeps them all.
"""

from harness_api.bus.consumer import Consumer, Handler
from harness_api.bus.interface import TOPICS, Bus, DeadLetter, Message, Publisher, Topic
from harness_api.bus.memory import MemoryBus
from harness_api.bus.streams import RedisBus

__all__ = [
    "TOPICS",
    "Bus",
    "Consumer",
    "DeadLetter",
    "Handler",
    "MemoryBus",
    "Message",
    "Publisher",
    "RedisBus",
    "Topic",
]
