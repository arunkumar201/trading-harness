"""The factor lab. Its factors and their analysis are copied from Vibe-Trading and Qlib."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from harness_api.context import Role
from harness_api.integrations.spec import IntegrationJob, IntegrationSpec
from harness_api.permission import Permission
from harness_api.vibe_factors.settings import ID, FactorSettings

if TYPE_CHECKING:
    from fastapi import APIRouter

    from harness_api.services import Services


def _router() -> APIRouter:
    from harness_api.vibe_factors.routes import router

    return router


def _jobs(services: Services) -> Mapping[str, IntegrationJob]:
    from harness_api.vibe_factors.runs import KIND, factor_job

    return {KIND: IntegrationJob(factor_job(services.pool))}


SPEC = IntegrationSpec(
    id=ID,
    title="Factor lab",
    summary="Tests whether one of 154 price and volume factors ranked stocks by what came next.",
    category="research",
    licence="Vibe-Trading and Microsoft Qlib's Alpha158, both MIT. The files are copied into "
    "vendor/vibe-factors with their notices. It uses this app's own prices.",
    adds=(
        "The Factor lab screen: pick a factor, a horizon and a sector, and see its record",
        "Tests that run in the worker and are kept for each person",
        "A warning that grows with the number of factors tried",
    ),
    settings=FactorSettings,
    processes=("api", "worker"),
    jobs=_jobs,
    router=_router,
    permissions=(
        Permission(
            "factors.run",
            "Markets and research",
            "Start and stop factor tests",
            Role.TRADER,
            ("POST /factor-runs", "POST /factor-runs/{run_id}/cancel"),
        ),
    ),
)
