"""Runs queued research and background jobs. Start as many as you like: one worker takes each."""

from __future__ import annotations

import asyncio

import structlog

from harness_api.db import is_up
from harness_api.runtime import Process, run
from harness_api.services import Overrides, build_services
from harness_api.settings import Settings
from harness_api.worker.jobs import all_jobs, backtest_jobs, goal_jobs
from harness_api.worker.queue import JobQueue
from harness_api.worker.runner import JobRunner
from harness_api.worker.scheduler import Scheduler

log = structlog.get_logger("harness_api.worker")

# A job gets 3 seconds before it is told to stop, and then a moment to go back to the queue.
_GRACE_SECONDS = 8.0


async def work(process: Process) -> None:
    services = await build_services(process.settings, Overrides(warm_up=False), trading=False)
    queue = JobQueue(services.sessions)
    functions, plans = all_jobs(services, queue)
    working = [
        asyncio.create_task(services.research.service.work(process.stop)),
        asyncio.create_task(
            JobRunner(queue, functions, is_on=services.integrations.job_is_on).work(process.stop)
        ),
        asyncio.create_task(
            JobRunner(queue, backtest_jobs(services), slots=process.settings.backtest_workers).work(
                process.stop
            )
        ),
        asyncio.create_task(JobRunner(queue, goal_jobs(services)).work(process.stop)),
        asyncio.create_task(Scheduler(queue, plans).work(process.stop)),
    ]
    stopping = asyncio.create_task(process.stop.wait())
    process.ready(lambda: is_up(services.engine))
    log.info("worker_started")
    try:
        await asyncio.wait({*working, stopping}, return_when=asyncio.FIRST_COMPLETED)
        # Work may take minutes. Give it a moment, then leave it to resume where it was.
        await asyncio.wait(working, timeout=_GRACE_SECONDS if process.stop.is_set() else 0)
        for task in working:
            task.cancel()
        ended = await asyncio.gather(*working, return_exceptions=True)
        for error in ended:
            if isinstance(error, Exception):
                raise error
    finally:
        stopping.cancel()
        await services.close()


if __name__ == "__main__":
    settings = Settings()
    run("worker", work, settings, settings.worker_port)
