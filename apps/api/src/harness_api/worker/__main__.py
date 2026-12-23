"""Runs queued research. Start as many as you like: each run is claimed by one worker."""

from __future__ import annotations

import asyncio
import contextlib

import structlog

from harness_api.db import is_up
from harness_api.runtime import Process, run
from harness_api.services import Overrides, build_services
from harness_api.settings import Settings

log = structlog.get_logger("harness_api.worker")

_GRACE_SECONDS = 5.0


async def work(process: Process) -> None:
    services = await build_services(process.settings, Overrides(warm_up=False), trading=False)
    research = asyncio.create_task(services.research.service.work(process.stop))
    stopping = asyncio.create_task(process.stop.wait())
    process.ready(lambda: is_up(services.engine))
    log.info("worker_started")
    try:
        await asyncio.wait({research, stopping}, return_when=asyncio.FIRST_COMPLETED)
        # A run may take minutes. Give it a moment, then leave it to resume from its checkpoint.
        await asyncio.wait({research}, timeout=_GRACE_SECONDS)
        research.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await research
    finally:
        stopping.cancel()
        await services.close()


if __name__ == "__main__":
    settings = Settings()
    run("worker", work, settings, settings.worker_port)
