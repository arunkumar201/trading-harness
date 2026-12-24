"""Reads training runs from an MLflow server over its REST API. The browser never talks to it.

Every sentence of an error here is ours: MLflow's own may hold the server's address.
"""

from __future__ import annotations

from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field, ValidationError

from harness_api.training.settings import MlflowIntegration

MOST_RUNS = 200


class MlflowDown(Exception):
    """It gave no usable answer. The message is safe to show."""


class MlflowRefused(MlflowDown):
    """It answers, but refuses us: a wrong login, or an address that it doesn't know as its own."""


class _Info(BaseModel):
    run_id: str
    status: str = "UNKNOWN"
    start_time: int = 0  # Unix ms


class _Item(BaseModel):
    key: str
    value: float | str


class _Data(BaseModel):
    metrics: list[_Item] = []
    params: list[_Item] = []
    tags: list[_Item] = []


class MlflowRun(BaseModel):
    """One run as MLflow has it: outside text, checked."""

    info: _Info
    data: _Data = Field(default_factory=_Data)

    def metric(self, key: str) -> float | None:
        found = next((item.value for item in self.data.metrics if item.key == key), None)
        return found if isinstance(found, float) else None

    def param(self, key: str) -> str | None:
        return next((str(item.value) for item in self.data.params if item.key == key), None)

    def tag(self, key: str) -> str | None:
        return next((str(item.value) for item in self.data.tags if item.key == key), None)


class _Page(BaseModel):
    runs: list[MlflowRun] = []


class _One(BaseModel):
    run: MlflowRun


class MlflowClient:
    def __init__(
        self,
        address: str,
        user: str | None,
        password: str | None,
        chosen: MlflowIntegration,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._http = httpx.AsyncClient(
            base_url=address.rstrip("/") + "/api/2.0/mlflow/",
            auth=(user, password) if user and password else None,
            timeout=chosen.timeout_seconds,
            transport=transport,
        )
        self._experiment = chosen.experiment

    async def close(self) -> None:
        await self._http.aclose()

    async def experiment_id(self) -> str | None:
        """None while nothing was logged yet."""
        found = await self._ask(
            "GET", "experiments/get-by-name", params={"experiment_name": self._experiment}
        )
        experiment = found.get("experiment") if found else None
        return str(experiment["experiment_id"]) if isinstance(experiment, dict) else None

    async def runs(self) -> list[MlflowRun]:
        """The newest ones, newest first."""
        experiment = await self.experiment_id()
        if experiment is None:
            return []
        asked = {
            "experiment_ids": [experiment],
            "max_results": MOST_RUNS,
            "order_by": ["attributes.start_time DESC"],
        }
        return self._read(_Page, await self._ask("POST", "runs/search", json=asked) or {}).runs

    async def run(self, run_id: str) -> MlflowRun | None:
        found = await self._ask("GET", "runs/get", params={"run_id": run_id})
        return self._read(_One, found).run if found else None

    async def _ask(
        self, method: Literal["GET", "POST"], path: str, **what: Any
    ) -> dict[str, Any] | None:
        """None when it says that there is no such thing."""
        try:
            reply = await self._http.request(method, path, **what)
        except httpx.HTTPError as error:
            raise MlflowDown("The MLflow server doesn't answer.") from error
        if reply.status_code == 403 and "Invalid Host header" in reply.text:
            raise MlflowRefused(
                "MLflow doesn't take calls under the name in its address. Start it with "
                "--allowed-hosts and that name and port."
            )
        if reply.status_code in (401, 403):
            raise MlflowRefused("MLflow refused the user name and password in .env.")
        try:
            body = reply.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise MlflowDown("What answers at that address is not MLflow.")
        if body.get("error_code") == "RESOURCE_DOES_NOT_EXIST":
            return None
        if reply.status_code != 200:
            raise MlflowDown(f"MLflow answered with an error ({reply.status_code}).")
        return body

    @staticmethod
    def _read[M: BaseModel](kind: type[M], body: dict[str, Any]) -> M:
        try:
            return kind.model_validate(body)
        except ValidationError as error:
            raise MlflowDown("MLflow answered in a way this version doesn't know.") from error
