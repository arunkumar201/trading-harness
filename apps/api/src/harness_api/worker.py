"""The worker process: runs queued research. ``python -m harness_api.worker``."""

from __future__ import annotations

import asyncio
import contextlib
import signal

import structlog

from harness_api.logs import configure_logging
from harness_api.services import Overrides, build_services
from harness_api.settings import Settings

log = structlog.get_logger("harness_api.worker")

_GRACE_SECONDS = 5.0


async def main() -> None:
    settings = Settings()
    configure_logging(settings.log_level, settings.secret_values())
    services = await build_services(settings, Overrides(warm_up=False), trading=False)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for number in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(number, stop.set)
    log.info("worker_started")
    work = asyncio.create_task(services.research.service.work(stop))
    stopping = asyncio.create_task(stop.wait())
    try:
        await asyncio.wait({work, stopping}, return_when=asyncio.FIRST_COMPLETED)
        # A run may take minutes. Give it a moment, then leave it to resume from its checkpoint.
        await asyncio.wait({work}, timeout=_GRACE_SECONDS)
        work.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await work
    finally:
        stopping.cancel()
        await services.close()


if __name__ == "__main__":
    asyncio.run(main())
