"""The jobs that the worker runs. To add one, give its kind a function here, and a plan if it runs
by the clock."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from harness_api import goals
from harness_api.backtest_runs import KIND
from harness_api.forecasts import Models
from harness_api.services import Services
from harness_api.store import BacktestStore
from harness_api.worker.jobs import app_prices, events
from harness_api.worker.jobs.backtest import BacktestJob
from harness_api.worker.jobs.forecast import NightlyForecasts, provider_prices
from harness_api.worker.jobs.ingest import DailyPrices, daily_source
from harness_api.worker.jobs.sample_model import SampleModels
from harness_api.worker.queue import JobQueue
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


def goal_jobs(services: Services) -> Mapping[str, JobFunction]:
    """A runner of their own too: many are due at the same minute, and each waits for a model."""
    return {goals.KIND: services.goal_runs.job}


def all_jobs(
    services: Services, queue: JobQueue
) -> tuple[Mapping[str, JobFunction], Sequence[Plan]]:
    settings = services.settings
    forecasts = NightlyForecasts(
        queue,
        services.sessions,
        services.audit,
        settings.forecast_dir,
        provider_prices(services.provider),
    )
    samples = SampleModels(
        Models(services.sessions, services.audit),
        forecasts,
        services.provider_factory,
        settings.forecast_dir,
        wanted=settings.sample_models and services.provider.synthetic,
    )
    functions: dict[str, JobFunction] = {
        **forecasts.functions(),
        **samples.functions(),
        events.KIND: events.collect(services.worldmonitor, services.world_events),
    }
    plans: list[Plan] = [forecasts.plan, samples.plan, services.goals.due]
    if settings.worldmonitor_url:  # without WorldMonitor there is nothing to collect
        plans.append(events.plan)
    if settings.market_provider == "bhavcopy" and settings.market_sync:
        functions.update(app_prices.AppPrices().functions())
        plans.append(app_prices.plan)
    for name in settings.daily_prices:
        prices = DailyPrices(daily_source(name, settings.market_data_dir), queue, services.sessions)
        functions.update(prices.functions())
        plans.append(prices.plan)
    return functions, plans
