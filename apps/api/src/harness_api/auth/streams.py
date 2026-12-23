"""Ends an open stream when the caller's access ends. A request is checked once, at its start."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable

CHECK_SECONDS = 5.0


async def while_allowed(
    stream: AsyncGenerator[bytes], allowed: Callable[[], Awaitable[bool]]
) -> AsyncGenerator[bytes]:
    """Pass the stream on, and ask every few seconds, also while it is quiet, whether to go on."""
    clock = asyncio.get_running_loop().time
    due = clock() + CHECK_SECONDS
    waiting: asyncio.Future[bytes] | None = None
    try:
        while True:
            waiting = waiting or asyncio.ensure_future(anext(stream))
            await asyncio.wait({waiting}, timeout=max(0.0, due - clock()))
            if clock() >= due:
                if not await allowed():
                    return
                due = clock() + CHECK_SECONDS
            if waiting.done():
                try:
                    item = waiting.result()
                except StopAsyncIteration:
                    return
                waiting = None
                yield item
    finally:
        if waiting is not None:
            waiting.cancel()
            await asyncio.gather(waiting, return_exceptions=True)
        await stream.aclose()
