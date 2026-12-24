"""Server-sent events for the real-time analysis."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator

from harness_analysis import Update
from harness_analysis.service import VIEWS_PER_TURN

KEEP_ALIVE_SECONDS = 15.0


async def _next(updates: AsyncGenerator[Update, None]) -> Update | None:
    return await anext(updates, None)


async def as_json(update: Update) -> str:
    """The same as ``model_dump_json``. Each analysis is written once for all listeners."""
    analyses = []
    for start in range(0, len(update.analyses), VIEWS_PER_TURN):
        analyses += [a.json_text for a in update.analyses[start : start + VIEWS_PER_TURN]]
        await asyncio.sleep(0)
    news = ",".join(event.model_dump_json() for event in update.events)
    return f'{{"analyses":[{",".join(analyses)}],"events":[{news}]}}'


async def events(
    updates: AsyncGenerator[Update, None], keep_alive: float = KEEP_ALIVE_SECONDS
) -> AsyncGenerator[bytes]:
    """One ``update`` event per change, and a comment line while the market is quiet.

    It ends when the updates do."""
    waiting: asyncio.Future[Update | None] | None = None
    try:
        while True:
            waiting = waiting or asyncio.ensure_future(_next(updates))
            done, _ = await asyncio.wait({waiting}, timeout=keep_alive)
            if not done:
                yield b": still working\n\n"
                continue
            waiting = None
            update = done.pop().result()
            if update is None:  # the analysis was turned off
                return
            body = await as_json(update)
            yield f"event: update\ndata: {body}\n\n".encode()
    finally:
        if waiting is not None:
            waiting.cancel()
            await asyncio.gather(waiting, return_exceptions=True)
        await updates.aclose()
