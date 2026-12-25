"""The jobs that the worker runs. To add one, give its kind a function here, and a plan if it runs
by the clock. The job of an integration stands in its file in ``integrations/catalogue`` instead."""

from __future__ import annotations

from collections.abc import Awaitable, Iterable, Mapping, Sequence
from datetime import datetime
from functools import wraps

from harness_api import goals, lead_tests
from harness_api.alerts import checked_on_closes
from harness_api.backtest_runs import KIND
from harness_api.data_status import ANNOUNCEMENTS, SAMPLE, PriceDays
from harness_api.integrations.catalogue import catalogue
from harness_api.integrations.switches import Switches
from harness_api.services import Services
from harness_api.store import BacktestStore
from harness_api.worker.jobs import account_check, announcements, daily_alerts
from harness_api.worker.jobs.backtest import BacktestJob
from harness_api.worker.jobs.idea_desk import idea_desk
from harness_api.worker.jobs.ingest import DailyPrices, daily_source
from harness_api.worker.jobs.lead_test import LeadTestJob
from harness_api.worker.jobs.leads import daily_leads
from harness_api.worker.queue import JobQueue, NewJob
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
    lead_test = LeadTestJob(
        services.provider_factory,
        seconds=settings.backtest_run_seconds,
        memory_mb=settings.backtest_memory_mb,
    )
    return {KIND: job, lead_tests.KIND: lead_test}


def goal_jobs(services: Services) -> Mapping[str, JobFunction]:
    """A runner of their own too: many are due at the same minute, and each waits for a model."""
    return {goals.KIND: services.goal_runs.job}


def all_jobs(
    services: Services, queue: JobQueue
) -> tuple[Mapping[str, JobFunction], Sequence[Plan]]:
    settings = services.settings
    leads = daily_leads(services)
    functions: dict[str, JobFunction] = {**leads.functions()}
    plans: list[Plan] = [services.goals.due, leads.plan]
    checks = account_check.AccountChecks(
        queue, services.sessions, services.organisations, services.provider.name
    )
    functions.update(checks.functions())
    plans.append(account_check.plan)
    desk = idea_desk(services)
    functions.update(desk.functions())
    plans.append(desk.plan)
    if settings.announcements_sync:
        days = PriceDays(services.sessions, ANNOUNCEMENTS)
        functions.update(announcements.AnnouncementDays(days).functions())
        plans.append(announcements.plan)
    if checked_on_closes(services.provider, services.live):
        alerts = daily_alerts.nightly_alerts(services)
        functions.update(alerts.functions())
        plans.append(alerts.plan)
    if SAMPLE in settings.daily_prices:  # the exchanges' are integrations
        source = daily_source(SAMPLE, settings.market_data_dir)
        prices = DailyPrices(source, queue, services.sessions)
        functions.update(prices.functions())
        plans.append(prices.plan)
    for spec in catalogue().values():
        for kind, job in (spec.jobs(services) if spec.jobs else {}).items():
            if kind in functions:
                raise ValueError(f"two jobs are called {kind}")
            functions[kind] = job.run
            services.integrations.add_job(kind, spec.id)
            if job.plan is not None:
                plans.append(_while_on(services.integrations, spec.id, job.plan))
    return functions, plans


def _while_on(switches: Switches, integration: str, plan: Plan) -> Plan:
    @wraps(plan)
    def due(now: datetime) -> Iterable[NewJob] | Awaitable[Iterable[NewJob]]:
        return plan(now) if switches.is_on(integration) else ()

    return due
