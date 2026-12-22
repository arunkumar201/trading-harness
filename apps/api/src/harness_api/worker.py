"""The worker process: runs queued research. ``python -m harness_api.worker``."""

from __future__ import annotations

import asyncio
import signal

import structlog

from harness_api.logs import configure_logging
from harness_api.services import Overrides, build_services
from harness_api.settings import Settings

log = structlog.get_logger("harness_api.worker")


async def main() -> None:
    settings = Settings()
    configure_logging(settings.log_level, settings.secret_values())
    services = await build_services(settings, Overrides(warm_up=False), trading=False)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for number in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(number, stop.set)
    log.info("worker_started")
    try:
        await services.research.service.work(stop)
    finally:
        await services.close()


if __name__ == "__main__":
    asyncio.run(main())
