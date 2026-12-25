"""What an operator sees of the platform, and the two things that can be done to a job."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from api_support import Client
from harness_api.context import Caller, acting_as
from harness_api.db import BackupRunRow, JobRow
from harness_api.tenancy import across
from harness_api.worker.queue import JobQueue, JobStatus, NewJob
from sqlalchemy import insert, update

URL = "/api/v1/platform"


async def make_jobs(client: Client) -> JobQueue:
    queue = JobQueue(client.services.sessions)
    await queue.add(NewJob("evening:1", "evening", {"secret": "what a person asked"}))
    await queue.add(NewJob("evening:2", "evening"))
    await queue.add(NewJob("news:1", "news"))
    with across("jobs"):  # a job of the platform is no customer's to change
        async with client.services.sessions.begin() as session:
            await session.execute(
                update(JobRow)
                .where(JobRow.id == "evening:2")
                .values(status=JobStatus.FAILED, attempts=5, error="The file was not there.")
            )
    return queue


async def test_jobs_are_filtered_paged_and_say_no_payload(client: Client) -> None:
    await make_jobs(client)
    page = (await client.get(f"{URL}/jobs", params={"limit": 2})).json()
    assert page["total"] == 3 and len(page["jobs"]) == 2 and page["kinds"] == ["evening", "news"]
    assert page["counts"] == {"queued": 2, "running": 0, "done": 0, "failed": 1, "cancelled": 0}
    rest = (await client.get(f"{URL}/jobs", params={"limit": 2, "offset": 2})).json()["jobs"]
    assert len({job["key"] for job in [*page["jobs"], *rest]}) == 3
    reply = await client.get(f"{URL}/jobs", params={"status": "failed", "kind": "evening"})
    (failed,) = reply.json()["jobs"]
    assert failed["key"] == "evening:2" and failed["error"] == "The file was not there."
    assert "payload" not in failed
    assert (await client.get(f"{URL}/jobs", params={"status": "lost"})).status_code == 422


async def test_an_operator_sees_the_jobs_of_every_customer(client: Client) -> None:
    with acting_as(Caller(organisation_id="other")):
        queue = JobQueue.ours(client.services.sessions)
        await queue.add(NewJob("backtest:theirs", "backtest", {"secret": "what a person asked"}))
    reply = await client.get(f"{URL}/jobs")
    assert [job["key"] for job in reply.json()["jobs"]] == ["backtest:theirs"]
    assert "what a person asked" not in reply.text
    seen = {part["name"]: part for part in (await client.get(f"{URL}/health")).json()["parts"]}
    assert "1 waiting" in seen["jobs"]["detail"]
    assert (await client.post(f"{URL}/jobs/backtest:theirs/cancel")).json()["status"] == "cancelled"


async def test_retry_and_cancel_are_audited_once(client: Client) -> None:
    queue = await make_jobs(client)
    again = (await client.post(f"{URL}/jobs/evening:2/retry")).json()
    assert again["status"] == "queued" and again["attempts"] == 0 and again["error"] is None
    assert (await client.post(f"{URL}/jobs/evening:2/retry")).status_code == 409
    stopped = (await client.post(f"{URL}/jobs/news:1/cancel")).json()
    assert stopped["status"] == "cancelled"
    assert (await client.post(f"{URL}/jobs/news:1/cancel")).status_code == 409

    running = await queue.claim(["evening"])
    assert running is not None
    told = (await client.post(f"{URL}/jobs/{running.key}/cancel")).json()
    assert told["status"] == "running" and told["cancel_requested"] is True
    for action in ("retry", "cancel"):
        assert (await client.post(f"{URL}/jobs/nosuch/{action}")).status_code == 404

    log = (await client.get("/api/v1/audit")).json()["entries"]
    actions = [row["action"] for row in log if row["action"].startswith("job.")]
    assert actions == ["job.cancel", "job.cancel", "job.retry"]


async def test_the_overview_says_what_needs_a_look(client: Client) -> None:
    await make_jobs(client)
    seen = (await client.get(f"{URL}/health")).json()
    parts = {part["name"]: part for part in seen["parts"]}
    assert parts["database"]["level"] == "ok"
    assert parts["redis"]["level"] == "not_configured"
    assert parts["jobs"]["level"] == "warning" and parts["jobs"]["detail"].startswith("1 failed")
    assert parts["events"]["level"] == "not_configured"
    assert {one["process"]: one["instances"] for one in seen["processes"]} == {"api": 1}


async def test_events_wait_in_the_database_without_redis(client: Client) -> None:
    order = {"symbol": "ZELQORA", "side": "BUY", "quantity": 1}
    assert (await client.post("/api/v1/paper/orders", json=order)).status_code == 200
    page = (await client.get(f"{URL}/events")).json()
    assert page["waiting"] == len(page["events"]) > 0 and page["relay"] == "not_configured"
    assert "None is lost" in page["detail"] and page["lag_seconds"] >= 0
    assert all(e["published_at"] is None and "payload" not in e for e in page["events"])
    only = (await client.get(f"{URL}/events", params={"waiting": True, "limit": 1})).json()
    assert len(only["events"]) == 1 and only["waiting"] == page["waiting"]


async def test_backups_are_listed_newest_first(client: Client) -> None:
    now = datetime.now(UTC)
    rows = [
        {"stamp": f"s{age}", "finished_at": now - timedelta(days=age), "size_bytes": 10}
        for age in (3, 0, 1)
    ]
    async with client.services.sessions.begin() as session:
        await session.execute(insert(BackupRunRow), rows)
    seen = (await client.get(f"{URL}/backups")).json()
    assert [run["stamp"] for run in seen["runs"]] == ["s0", "s1", "s3"]
    on_postgres = client.services.engine.dialect.name == "postgresql"
    assert seen["level"] == ("warning" if on_postgres else "not_configured")  # no archive here
