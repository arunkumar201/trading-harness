"""Server-sent events for the real-time analysis."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator

from harness_analysis import Update

KEEP_ALIVE_SECONDS = 15.0


async def events(
    updates: AsyncGenerator[Update, None], keep_alive: float = KEEP_ALIVE_SECONDS
) -> AsyncIterator[bytes]:
    """One ``update`` event per change, and a comment line while the market is quiet."""
    waiting: asyncio.Future[Update] | None = None
    try:
        while True:
            waiting = waiting or asyncio.ensure_future(anext(updates))
            done, _ = await asyncio.wait({waiting}, timeout=keep_alive)
            if not done:
                yield b": still working\n\n"
                continue
            waiting = None
            body = done.pop().result().model_dump_json()
            yield f"event: update\ndata: {body}\n\n".encode()
    finally:
        if waiting is not None:
            waiting.cancel()
            await asyncio.gather(waiting, return_exceptions=True)
        await updates.aclose()
