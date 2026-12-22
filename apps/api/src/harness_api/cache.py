"""Small caches. Redis is optional: when it is missing or failing, memory takes over."""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Literal, Protocol

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError

log = structlog.get_logger("harness_api.cache")

RedisState = Literal["ok", "down", "not_configured"]


class Cache(Protocol):
    async def get(self, key: str) -> bytes | None: ...
    async def set(self, key: str, value: bytes, ttl: float) -> None: ...
    async def hit(self, key: str, window: float) -> int: ...
    async def state(self) -> RedisState: ...
    async def close(self) -> None: ...


class MemoryCache:
    def __init__(self, max_items: int = 512) -> None:
        self._items: OrderedDict[str, tuple[float, bytes]] = OrderedDict()
        self._counts: OrderedDict[str, tuple[float, int]] = OrderedDict()
        self._max = max_items

    def peek(self, key: str) -> bytes | None:
        item = self._items.get(key)
        if item is None:
            return None
        if item[0] < time.monotonic():
            del self._items[key]
            return None
        self._items.move_to_end(key)
        return item[1]

    def put(self, key: str, value: bytes, ttl: float) -> None:
        self._items[key] = (time.monotonic() + ttl, value)
        self._items.move_to_end(key)
        while len(self._items) > self._max:
            self._items.popitem(last=False)

    async def get(self, key: str) -> bytes | None:
        return self.peek(key)

    async def set(self, key: str, value: bytes, ttl: float) -> None:
        self.put(key, value, ttl)

    def count(self, key: str, window: float) -> int:
        """How often ``key`` was counted in the current window, this time included."""
        now = time.monotonic()
        ends, seen = self._counts.get(key, (0.0, 0))
        if ends <= now:
            ends, seen = now + window, 0
        self._counts[key] = (ends, seen + 1)
        self._counts.move_to_end(key)
        while len(self._counts) > self._max:
            self._counts.popitem(last=False)
        return seen + 1

    async def hit(self, key: str, window: float) -> int:
        return self.count(key, window)

    async def state(self) -> RedisState:
        return "not_configured"

    async def close(self) -> None:
        self._items.clear()


class RedisCache:
    """Redis with memory behind it. After an error Redis is left alone for a few seconds."""

    PREFIX = "harness:"

    def __init__(self, client: Redis, pause_seconds: float = 5.0) -> None:
        self._client = client
        self._memory = MemoryCache()
        self._pause = pause_seconds
        self._retry_at = 0.0

    @classmethod
    def from_url(cls, url: str) -> RedisCache:
        client = Redis.from_url(
            url, socket_timeout=0.25, socket_connect_timeout=0.25, max_connections=32
        )
        return cls(client)

    def _failed(self, exc: Exception) -> None:
        self._retry_at = time.monotonic() + self._pause
        log.warning("redis_unavailable", error=type(exc).__name__)

    async def get(self, key: str) -> bytes | None:
        if time.monotonic() >= self._retry_at:
            try:
                value = await self._client.get(self.PREFIX + key)
                if isinstance(value, bytes):
                    return value
            except (RedisError, OSError, TimeoutError) as exc:
                self._failed(exc)
        return self._memory.peek(key)

    async def set(self, key: str, value: bytes, ttl: float) -> None:
        self._memory.put(key, value, ttl)
        if time.monotonic() >= self._retry_at:
            try:
                await self._client.set(self.PREFIX + key, value, px=max(1, int(ttl * 1000)))
            except (RedisError, OSError, TimeoutError) as exc:
                self._failed(exc)

    async def hit(self, key: str, window: float) -> int:
        """Counted in Redis, so all processes share it, and here as well in case Redis is lost."""
        here = self._memory.count(key, window)
        if time.monotonic() < self._retry_at:
            return here
        try:
            async with self._client.pipeline(transaction=True) as pipe:
                pipe.set(self.PREFIX + key, 0, px=max(1, int(window * 1000)), nx=True)
                pipe.incr(self.PREFIX + key)
                return max(here, int((await pipe.execute())[1]))
        except (RedisError, OSError, TimeoutError) as exc:
            self._failed(exc)
            return here

    async def state(self) -> RedisState:
        try:
            await self._client.ping()
        except (RedisError, OSError, TimeoutError):
            return "down"
        return "ok"

    async def close(self) -> None:
        await self._client.aclose()


class ComputedCache:
    """Keeps ready-to-send bytes for slow, synchronous work.

    The work runs in a thread so the event loop stays free, and callers that ask for the same
    key at the same time share one run.
    """

    def __init__(self, ttl: float, max_items: int = 256) -> None:
        self._ttl = ttl
        self._cache = MemoryCache(max_items)
        self._running: dict[str, asyncio.Task[bytes]] = {}

    async def get(self, key: str, compute: Callable[[], bytes]) -> bytes:
        cached = self._cache.peek(key)
        if cached is not None:
            return cached
        task = self._running.get(key)
        if task is None:
            task = asyncio.create_task(asyncio.to_thread(compute))
            self._running[key] = task

            def finished(done: asyncio.Task[bytes]) -> None:
                self._running.pop(key, None)
                if not done.cancelled() and done.exception() is None:
                    self._cache.put(key, done.result(), self._ttl)

            task.add_done_callback(finished)
        # Shielded: one caller going away must not cancel the work the others wait for.
        return await asyncio.shield(task)
