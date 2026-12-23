"""The jobs that the worker runs. To add one, give its kind a function here, and a plan if it runs
by the clock."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from harness_api.forecasts import Models
from harness_api.services import Services
from harness_api.worker.jobs import events
from harness_api.worker.jobs.forecast import NightlyForecasts, provider_prices
from harness_api.worker.jobs.sample_model import SampleModels
from harness_api.worker.queue import JobQueue
from harness_api.worker.runner import JobFunction
from harness_api.worker.scheduler import Plan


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
    plans: list[Plan] = [forecasts.plan, samples.plan]
    if settings.worldmonitor_url:  # without WorldMonitor there is nothing to collect
        plans.append(events.plan)
    return functions, plans
