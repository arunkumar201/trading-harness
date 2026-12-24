"""MLflow: a private server that keeps every training run, to compare them."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from harness.tools import Connector

from harness_api.context import Role
from harness_api.integrations.spec import EnvValue, IntegrationJob, IntegrationSpec
from harness_api.permission import Permission
from harness_api.training.settings import MLFLOW, MlflowIntegration

if TYPE_CHECKING:
    from fastapi import APIRouter

    from harness_api.services import Services


async def _connect(services: Services, chosen: MlflowIntegration) -> Connector:
    from harness_api.training.experiments import MlflowConnector, client_of

    return MlflowConnector(client_of(services, chosen))


def _jobs(services: Services) -> Mapping[str, IntegrationJob]:
    from harness_api.forecasts import Models
    from harness_api.training.jobs import LOG
    from harness_api.training.mlflow_jobs import SYNC, MlflowJobs, Server
    from harness_api.worker.queue import JobQueue

    env = services.settings

    def server() -> Server:
        return Server(
            address=env.env_value("MLFLOW_TRACKING_URI") or "",
            user=env.env_value("MLFLOW_TRACKING_USERNAME"),
            password=env.env_value("MLFLOW_TRACKING_PASSWORD"),
            experiment=services.integrations.settings(MLFLOW, MlflowIntegration).experiment,
        )

    jobs = MlflowJobs(
        JobQueue(services.sessions),
        Models(services.sessions, services.audit),
        services.provider_factory,
        env.forecast_dir,
        server,
    )
    functions = jobs.functions()
    return {
        LOG: IntegrationJob(functions[LOG]),
        SYNC: IntegrationJob(functions[SYNC], jobs.plan),
    }


def _router() -> APIRouter:
    from harness_api.training.experiment_routes import api

    return api


SPEC = IntegrationSpec(
    id=MLFLOW,
    title="MLflow experiments",
    summary="Keeps the settings, scores and files of each training run, so that an admin can "
    "compare them and see how many were tried.",
    category="research",
    licence="Apache-2.0. It runs as a separate server, and this app uses its small client. No "
    "prices are sent to it, only models and their test reports.",
    adds=(
        "The Experiments view beside the models, with every training run side by side",
        "New runs in MLflow. Those it has stay there, and forecasts don't change",
    ),
    settings=MlflowIntegration,
    env=(
        EnvValue("MLFLOW_TRACKING_URI", "Address of its server", secret=False),
        EnvValue("MLFLOW_TRACKING_USERNAME", "User name, if it asks for one", required=False),
        EnvValue("MLFLOW_TRACKING_PASSWORD", "Password of that user", required=False),
    ),
    setup="Start an MLflow 3 server on the private network, with a database and a login of its "
    "own. Put its address in .env, with the user name and password, and restart this app.",
    processes=("api", "worker"),
    connect=_connect,
    jobs=_jobs,
    router=_router,
    permissions=(
        Permission(
            "experiments.read",
            "Administration",
            "Compare the training runs of the forecast models",
            Role.ADMIN,
            ("GET /admin/experiments", "GET /admin/experiments/{run_id}"),
        ),
    ),
)
