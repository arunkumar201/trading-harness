"""The jobs that the worker runs. To add one, give its kind a function here, and a plan if it runs
by the clock."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from harness_api.services import Services
from harness_api.worker.jobs import events
from harness_api.worker.runner import JobFunction
from harness_api.worker.scheduler import Plan


def all_jobs(services: Services) -> tuple[Mapping[str, JobFunction], Sequence[Plan]]:
    functions: dict[str, JobFunction] = {
        events.KIND: events.collect(services.worldmonitor, services.world_events),
    }
    # Without WorldMonitor there is nothing to collect.
    plans: list[Plan] = [events.plan] if services.settings.worldmonitor_url else []
    return functions, plans
