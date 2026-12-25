"""The factor lab from outside: turn it on, start a test, let a worker do it, read the result."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from api_support import Client, Connect, until
from harness.market import SyntheticProvider
from harness.research import factor_ic, factor_test
from harness_api.context import Caller, Role, acting_as
from harness_api.integrations.catalogue import catalogue
from harness_api.vibe_factors.runs import KIND, FactorLab, factor_job
from harness_api.worker.queue import JobQueue
from harness_api.worker.runner import JobRunner

SWITCH = "/api/v1/integrations/vibe_factors"
RUNS = "/api/v1/factor-runs"


@asynccontextmanager
async def worker(client: Client) -> AsyncIterator[None]:
    services, stop = client.services, asyncio.Event()
    services.integrations.add_job(KIND, "vibe_factors")
    runner = JobRunner(
        JobQueue(services.sessions),
        {KIND: factor_job(services.pool)},
        poll_seconds=0.05,
        is_on=services.integrations.job_is_on,
    )
    working = asyncio.create_task(runner.work(stop))
    try:
        yield
    finally:
        stop.set()
        await working


async def ended(client: Client, run_id: str) -> dict[str, Any]:
    found: dict[str, Any] = {}

    async def over() -> bool:
        found.update((await client.get(f"{RUNS}/{run_id}")).json())
        return found["state"] not in ("queued", "running")

    await until(over, 60)
    return found


async def test_a_test_from_the_switch_to_the_result(connect: Connect) -> None:
    async with connect() as client:
        off = await client.get("/api/v1/factors")
        assert off.status_code == 409 and off.json()["error"]["code"] == "integration_off"
        reply = await client.patch(SWITCH, json={"revision": 0, "enabled": True})
        assert reply.status_code == 200, reply.text
        choices = (await client.get("/api/v1/factors")).json()
        assert f"one of {len(choices['factors'])} " in catalogue()["vibe_factors"].summary
        assert choices["sectors"]
        assert next(f for f in choices["factors"] if f["id"] == "roc20")["themes"]

        started = await client.post(RUNS, json={"factor": "roc20", "horizon": 5, "years": 1})
        assert started.status_code == 202, started.text
        run_id = started.json()["id"]
        assert started.json()["state"] == "queued" and started.json()["result"] is None
        async with worker(client):
            done = await ended(client, run_id)
        assert done["state"] == "done", done["error"]
        result = done["result"]
        assert result["report"]["horizon"] == 5 and result["report"]["meta"]["synthetic"] is True
        assert 200 < len(result["days"]) < 260 and 0.9 < result["coverage"] <= 1
        listed = (await client.get(RUNS)).json()
        assert listed["tried"] == 1 and listed["runs"][0]["result"] is None

        stranger = Caller(kind="session", role=Role.TRADER, user="ben", user_id="ben-id")
        with acting_as(stranger):
            assert (await FactorLab(client.services).recent()).runs == []


async def test_what_cannot_work_is_refused_and_a_waiting_test_can_be_cancelled(
    connect: Connect,
) -> None:
    async with connect() as client:
        settings = {"runs_at_once": 1, "max_years": 2}
        body = {"revision": 0, "enabled": True, "settings": settings}
        assert (await client.patch(SWITCH, json=body)).status_code == 200
        for spec in (
            {"factor": "os.system"},
            {"factor": "roc20", "years": 3},
            {"factor": "roc20", "sector": "No such"},
        ):
            assert (await client.post(RUNS, json=spec)).status_code == 400
        first = (await client.post(RUNS, json={"factor": "roc20", "years": 1})).json()
        busy = await client.post(RUNS, json={"factor": "ma20", "years": 1})
        assert busy.status_code == 429
        gone = await client.post(f"{RUNS}/{first['id']}/cancel")
        assert gone.json()["state"] == "canceled"
        assert (await client.post(f"{RUNS}/{first['id']}/cancel")).status_code == 409
        assert (await client.get(f"{RUNS}/nosuch")).status_code == 404


def test_the_days_agree_with_the_short_report() -> None:
    provider = SyntheticProvider()
    whole = factor_test(provider, "roc20", horizon=5)
    assert whole.report == factor_ic(provider, "roc20", horizon=5)
    assert len(whole.days) == whole.report.observations
    mean = sum(day.ic for day in whole.days) / len(whole.days)
    assert whole.report.ic_mean is not None and abs(mean - whole.report.ic_mean) < 1e-3
