"""LightGBM: the models behind the forecasts, their training and the admin's Models screen."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from harness.tools import Connector

from harness_api.context import Role
from harness_api.integrations.spec import IntegrationJob, IntegrationSpec
from harness_api.permission import Permission
from harness_api.training.settings import LIGHTGBM, LightGbmIntegration

if TYPE_CHECKING:
    from fastapi import APIRouter

    from harness_api.services import Services


def _settings(services: Services) -> LightGbmIntegration:
    return services.integrations.settings(LIGHTGBM, LightGbmIntegration)


async def _connect(services: Services, chosen: LightGbmIntegration) -> Connector:
    from harness_api.forecasts import Models
    from harness_api.training.connector import ModelsConnector

    return ModelsConnector(Models(services.sessions, services.audit), services.provider)


def _jobs(services: Services) -> Mapping[str, IntegrationJob]:
    from harness_api.forecasts import Models
    from harness_api.training.jobs import TRAIN, ModelJobs
    from harness_api.worker.jobs.forecast import NightlyForecasts, provider_prices
    from harness_api.worker.jobs.sample_model import SampleModels
    from harness_api.worker.queue import JobQueue, utc_now

    env, queue = services.settings, JobQueue(services.sessions)
    models = Models(services.sessions, services.audit)
    nightly = NightlyForecasts(
        queue,
        services.sessions,
        services.audit,
        env.forecast_dir,
        provider_prices(services.provider, lambda: _settings(services).real_moves),
    )
    samples = SampleModels(
        models,
        nightly,
        services.provider_factory,
        env.forecast_dir,
        wanted=env.sample_models and services.provider.synthetic,
    )
    made = ModelJobs(
        queue,
        models,
        services.provider_factory,
        env.forecast_dir,
        lambda: _settings(services),
        lambda: nightly.last_session(utc_now()),
        sample=services.provider.synthetic,
        is_on=services.integrations.is_on,
    )
    plans = {"forecast_day": nightly.plan, "sample_model": samples.plan, TRAIN: made.plan}
    functions = {**nightly.functions(), **samples.functions(), **made.functions()}
    return {kind: IntegrationJob(run, plans.get(kind)) for kind, run in functions.items()}


def _router() -> APIRouter:
    from harness_api.training.routes import api

    return api


SPEC = IntegrationSpec(
    id=LIGHTGBM,
    title="LightGBM forecasts",
    summary="Trains the models behind the forecasts, tests them against simple rules, and makes "
    "each evening's forecasts.",
    category="signals",
    licence="MIT. Used as a library, also in a paid product. Prices need a licence that allows "
    "derived data.",
    adds=(
        "New forecasts each evening. Those already made stay readable",
        "Training a model, with its test report, on the Models screen of the admin",
        "Promoting a model that passed every check, and retiring one",
    ),
    settings=LightGbmIntegration,
    setup="For real prices set MARKET_PROVIDER=bhavcopy, then load the daily files, and the splits "
    "and bonuses.",
    processes=("api", "worker"),
    # The app made forecasts before there was a switch for it.
    on_by_default=lambda env: True,
    connect=_connect,
    jobs=_jobs,
    router=_router,
    permissions=(
        Permission(
            "models.read",
            "Administration",
            "See the forecast models and how each was tested",
            Role.ADMIN,
            ("GET /admin/models", "GET /admin/models/{model_id}"),
        ),
        Permission(
            "models.manage",
            "Administration",
            "Train, promote and retire forecast models",
            Role.ADMIN,
            (
                "POST /admin/models/trainings",
                "POST /admin/models/trainings/{training_id}/cancel",
                "POST /admin/models/{model_id}/stage",
            ),
            recent_login=True,
        ),
    ),
)
