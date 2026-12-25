"""One press tests the rule of a lead on past prices, from the API through the queue to a worker."""

from __future__ import annotations

import asyncio
from functools import partial
from typing import Any, cast

import pytest
from api_support import (
    LAST_SESSION,
    PROVIDER,
    Client,
    make_provider,
)
from harness.market import SyntheticProvider
from harness_analysis.leads import shares
from harness_analysis.leads.evaluate import evaluate
from harness_analysis.leads.rules import pick
from harness_api.context import Caller, acting_as
from harness_api.http import ApiError
from harness_api.lead_tests import LeadTests
from harness_api.worker.jobs import backtest_jobs, lead_test
from harness_api.worker.queue import JobQueue
from harness_api.worker.runner import NotYet, Run
from lead_test_support import (
    RULE_TESTS,
    lead_test_in,
    lead_test_worker,
    make_hungry_provider,
    make_stuck_provider,
)


async def start(client: Client, rule: str = "breakout") -> Any:
    reply = await client.post(RULE_TESTS, json={"rule": rule})
    assert reply.status_code == 202, reply.text
    return reply.json()


async def test_the_result_names_the_period_the_count_and_the_charges(client: Client) -> None:
    waiting = await start(client)
    assert (waiting["state"], waiting["report"], waiting["synthetic"]) == ("queued", None, True)
    assert (await start(client))["id"] == waiting["id"]  # still one test

    async with lead_test_worker(client):
        done = await lead_test_in(client, waiting["id"], "done")
    panel = PROVIDER.panel(shares(PROVIDER, gone=True))
    expected = evaluate(partial(pick, only=("breakout",)), panel, PROVIDER.meta())
    report = done["report"]
    assert (report["first"], report["last"]) == (str(expected.first), "2026-12-18")
    assert (report["days"], report["stocks"]) == (expected.days, 40)
    assert (report["data_version"], report["synthetic"]) == (expected.data_version, True)
    assert "0.1% transaction tax" in report["charges"] and "₹15.34" in report["charges"]
    assert [result["horizon"] for result in report["results"]] == [5, 20]
    for shown, result in zip(report["results"], expected.results, strict=True):
        assert result.leads > 0 and result.difference is not None
        assert shown["leads"] == result.leads
        assert shown["difference_pct"] == pytest.approx(100 * result.difference)
    assert any("left the exchange" in caution for caution in report["cautions"])

    # It is there for everyone, without another run.
    again = await client.post(RULE_TESTS, json={"rule": "breakout"})
    assert again.status_code == 200 and again.json() == done
    with acting_as(Caller(organisation_id="another")):
        assert await client.services.lead_tests.get(waiting["id"]) is not None


async def test_new_prices_and_another_rule_make_a_new_test(client: Client) -> None:
    first = await start(client)
    assert (await start(client, "announcement"))["id"] != first["id"]
    PROVIDER.next_session()
    assert (await start(client))["id"] != first["id"]


async def test_the_announcement_rule_is_asked_from_the_first_announcement_on(
    client: Client,
) -> None:
    waiting = await start(client, "announcement")
    async with lead_test_worker(client):
        report = (await lead_test_in(client, waiting["id"], "done"))["report"]
    assert report["last"] == str(LAST_SESSION)
    assert report["days"] < 10  # the sample has a few announcements of the last days


class RealPrices(SyntheticProvider):
    synthetic = False


async def test_made_up_announcements_never_test_a_rule_on_real_prices(client: Client) -> None:
    services = client.services
    tests = LeadTests(
        JobQueue(services.sessions),
        RealPrices(end=LAST_SESSION),
        services.announcements,
        before_run=services.limits.backtest,
        code_version="test",
    )
    with pytest.raises(ApiError, match="No company announcements are loaded"):
        await tests.start("announcement")
    assert (await tests.start("breakout")).state == "queued"  # this one needs none


async def test_a_test_that_takes_too_long_ends_and_can_be_tried_again(client: Client) -> None:
    waiting = await start(client)
    async with lead_test_worker(client, make_stuck_provider, seconds=0.5):
        failed = await lead_test_in(client, waiting["id"], "failed")
    assert failed["error"] == "The test took longer than 0.5 seconds."
    assert failed["report"] is None
    again = await start(client)
    assert (again["id"], again["state"], again["error"]) == (waiting["id"], "queued", None)


async def test_a_test_that_needs_too_much_memory_fails_with_a_reason(client: Client) -> None:
    waiting = await start(client)
    async with lead_test_worker(client, make_hungry_provider, memory_mb=1024):
        failed = await lead_test_in(client, waiting["id"], "failed")
    assert failed["error"] == "The test needed more than 1024 MB of memory."


class FakeRun:
    def __init__(self) -> None:
        self.payload = {"rule": "breakout"}
        self.progress: dict[str, Any] = {}

    async def save(self, progress: dict[str, Any]) -> None:
        self.progress = progress


async def test_one_test_runs_at_a_time_and_a_saved_one_not_again() -> None:
    job = lead_test.LeadTestJob(make_provider, seconds=60, memory_mb=2048)
    first, second = FakeRun(), FakeRun()
    running = asyncio.create_task(job(cast("Run", first)))
    await asyncio.sleep(0)
    with pytest.raises(NotYet, match="Another rule"):
        await job(cast("Run", second))
    await running
    assert first.progress["report"]["days"] > 0

    stuck = lead_test.LeadTestJob(make_stuck_provider, seconds=0.5, memory_mb=2048)
    await stuck(cast("Run", first))  # its worker died after saving, so there is nothing to do


async def test_the_worker_knows_the_job_and_strangers_ids_are_refused(client: Client) -> None:
    assert "lead_test" in backtest_jobs(client.services)
    assert (await client.get(f"{RULE_TESTS}/{'0' * 32}")).status_code == 404
    assert (await client.get(f"{RULE_TESTS}/backtest:1")).status_code == 422
    assert (await client.post(RULE_TESTS, json={"rule": "mine"})).status_code == 422
