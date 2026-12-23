"""The jobs that the worker runs. To add one, give its kind a function here, and a plan if it runs
by the clock."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from harness_api.backtest_runs import KIND
from harness_api.services import Services
from harness_api.store import BacktestStore
from harness_api.worker.jobs.backtest import BacktestJob
from harness_api.worker.runner import JobFunction
from harness_api.worker.scheduler import Plan


def backtest_jobs(services: Services) -> Mapping[str, JobFunction]:
    """These get a runner of their own, so that long ones never hold up the others."""
    settings = services.settings
    job = BacktestJob(
        BacktestStore(services.sessions),
        services.provider_factory,
        seconds=settings.backtest_run_seconds,
        memory_mb=settings.backtest_memory_mb,
    )
    return {KIND: job}


def all_jobs(services: Services) -> tuple[Mapping[str, JobFunction], Sequence[Plan]]:
    return {}, ()
