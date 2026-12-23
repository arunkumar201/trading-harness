"""The bus on Redis Streams: one stream per topic, one consumer group per kind of process.

Needs Redis 8.2 or newer, for ``XADD ... ACKED``.
"""

from __future__ import annotations

from typing import Any, Self

import structlog
from harness.events import EventEnvelope
from redis.asyncio import Redis
from redis.exceptions import ResponseError

from harness_api.bus.interface import DeadLetter, Message, Topic

log = structlog.get_logger("harness_api.bus")

_PREFIX = "harness:bus:"


def _stream(topic: Topic) -> str:
    return f"{_PREFIX}{topic}"


def _dead(topic: Topic) -> str:
    return f"{_PREFIX}{topic}.dead"


class RedisBus:
    def __init__(self, redis: Redis, *, keep: int = 100_000) -> None:
        """``keep`` is about how many finished messages stay in a topic."""
        self._redis = redis
        self._keep = keep

    @classmethod
    def from_url(cls, url: str) -> Self:
        # Longer than any wait in ``read``.
        return cls(Redis.from_url(url, socket_timeout=5, socket_connect_timeout=5))

    async def publish(self, topic: Topic, event: EventEnvelope[Any]) -> None:
        await self._add(self._redis, topic, event.model_dump_json().encode())

    async def _add(self, redis: Redis, topic: Topic, data: bytes) -> None:
        # ACKED: a consumer that fell behind makes the stream longer. It never loses a message.
        await redis.xadd(_stream(topic), {"data": data}, maxlen=self._keep, ref_policy="ACKED")

    async def join(self, topic: Topic, consumer: str) -> None:
        try:
            await self._redis.xgroup_create(_stream(topic), consumer, id="0", mkstream=True)
        except ResponseError as error:
            if "BUSYGROUP" not in str(error):
                raise

    async def read(self, topic: Topic, consumer: str, member: str, wait: float) -> Message | None:
        reply: Any = await self._redis.xreadgroup(
            consumer,
            member,
            {_stream(topic): ">"},
            count=1,
            block=int(wait * 1000) or None,  # 0 would wait for ever
        )
        for _, messages in reply.items() if isinstance(reply, dict) else reply or ():
            for id_, fields in messages:
                return Message(id_.decode(), fields.get(b"data", b""), tries=1)
        return None

    async def claim(self, topic: Topic, consumer: str, member: str, idle: float) -> Message | None:
        stream, start = _stream(topic), "0-0"
        while True:
            reply: Any = await self._redis.xautoclaim(
                stream, consumer, member, int(idle * 1000), start, count=1
            )
            start, messages, lost = reply[0].decode(), reply[1], reply[2]
            if lost:  # someone deleted it from the stream by hand
                log.error("bus_messages_lost", topic=topic, consumer=consumer, count=len(lost))
            for id_, fields in messages:
                pending: Any = await self._redis.xpending_range(stream, consumer, id_, id_, 1)
                if pending:  # else its last owner finished it just now
                    tries = pending[0]["times_delivered"]
                    return Message(id_.decode(), fields.get(b"data", b""), tries)
            if start == "0-0":
                return None

    async def uncount(self, topic: Topic, consumer: str, member: str, message: Message) -> None:
        await self._redis.xclaim(
            _stream(topic),
            consumer,
            member,
            min_idle_time=0,
            message_ids=[message.id],
            retrycount=message.tries - 1,
            justid=True,  # or this claim would count as well
        )

    async def ack(self, topic: Topic, consumer: str, message: Message) -> None:
        await self._redis.xack(_stream(topic), consumer, message.id)

    async def bury(self, topic: Topic, consumer: str, message: Message, error: str) -> None:
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.xadd(
                _dead(topic),
                {
                    "data": message.data,
                    "consumer": consumer,
                    "tries": message.tries,
                    "error": error,
                },
            )
            pipe.xack(_stream(topic), consumer, message.id)
            await pipe.execute()

    async def dead(self, topic: Topic) -> list[DeadLetter]:
        letters: Any = await self._redis.xrange(_dead(topic))
        return [
            DeadLetter(
                id_.decode(),
                fields[b"data"],
                fields[b"consumer"].decode(),
                int(fields[b"tries"]),
                fields[b"error"].decode(),
            )
            for id_, fields in letters
        ]

    async def replay(self, topic: Topic, letter: DeadLetter) -> None:
        async with self._redis.pipeline(transaction=True) as pipe:
            await self._add(pipe, topic, letter.data)
            pipe.xdel(_dead(topic), letter.id)
            await pipe.execute()

    async def close(self) -> None:
        await self._redis.aclose()
