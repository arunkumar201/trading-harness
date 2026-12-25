"""NSE prices from the switch to the screen: turned on, loaded, watched and read by the app."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from api_support import Client, Connect, until
from harness_api.integrations.catalogue import nse_prices
from harness_api.prices import price_provider
from harness_api.services import Services
from harness_api.settings import Settings
from harness_api.worker.jobs import all_jobs, ingest, share_actions
from harness_api.worker.queue import JobQueue, JobStatus
from harness_api.worker.runner import JobRunner
from harness_market import BarStore
from test_ingest_jobs import Exchange

NSE = "/api/v1/integrations/nse_prices"
LOADS = "/api/v1/data/backfills"
FROM, SPLIT, TO = date(2026, 12, 14), date(2026, 12, 17), date(2026, 12, 18)
ASK = {"source": "nse", "start": str(FROM), "end": str(TO)}


@pytest.fixture
def exchange(monkeypatch: pytest.MonkeyPatch) -> Exchange:
    files = Exchange()
    files.publish(*(FROM + timedelta(days=n) for n in range(5)))
    monkeypatch.setattr(ingest, "http_fetch", lambda timeout=30: files)
    listed = [
        {
            "symbol": "INFY",
            "series": "EQ",
            "exDate": f"{SPLIT:%d-%b-%Y}",
            "subject": "Bonus 1:1",
        }
    ]
    monkeypatch.setattr(
        share_actions, "http_actions", lambda: lambda start, end: json.dumps(listed).encode()
    )
    monkeypatch.setattr(ingest, "NseDailySource", _without_pause(ingest.NseDailySource))
    return files


def _without_pause(source: Any) -> Callable[..., Any]:
    return lambda fetch: source(fetch, sleep=lambda seconds: None)


async def turn_on(client: Client) -> None:
    body = {"revision": 0, "enabled": True, "settings": {"terms_checked": True}}
    assert (await client.patch(NSE, json=body)).status_code == 200


async def work(services: Services, done: Callable[[], Any]) -> None:
    queue, stop = JobQueue(services.sessions), asyncio.Event()
    functions, _ = all_jobs(services, queue)
    runner = JobRunner(queue, functions, poll_seconds=0.02, is_on=services.integrations.job_is_on)
    working = asyncio.create_task(runner.work(stop))
    try:
        await until(done)
    finally:
        stop.set()
        await working


async def test_an_admin_loads_past_days_and_the_app_reads_them(
    connect: Connect, exchange: Exchange, tmp_path: Path
) -> None:
    folder = tmp_path / "prices"
    async with connect(
        market_data_dir=folder, market_provider="bhavcopy", market_sync=False
    ) as client:
        assert (await client.post(LOADS, json=ASK)).json()["error"]["code"] == "integration_off"
        await turn_on(client)
        started = await client.post(LOADS, json=ASK)
        assert started.status_code == 200, started.text
        assert (started.json()["status"], started.json()["sessions"]) == ("queued", None)

        async def finished() -> bool:
            queue = JobQueue(client.services.sessions)
            jobs = [await queue.get(f"nse_{what}:{FROM}:{TO}") for what in ("backfill", "actions")]
            return all(job is not None and job.status is JobStatus.DONE for job in jobs)

        await work(client.services, finished)
        (load,) = (await client.get(LOADS)).json()["backfills"]
        assert (load["status"], load["sessions"], load["done"], load["not_ok"]) == ("done", 5, 5, 0)
        sources = (await client.get("/api/v1/data/status")).json()["sources"]
        nse = next(source for source in sources if source["source"] == "nse")
        assert nse["last_complete_session"] == str(TO)
        assert (nse["collecting"], nse["on_screen"]) == (True, True)

    provider = price_provider("bhavcopy", folder)
    assert not provider.synthetic
    assert [i.symbol for i in provider.instruments()] == ["INFY", "TCS"]
    # A 1:1 bonus on the fourth day halves the days before it, and only on the screen.
    assert provider.panel(["INFY"])["close"]["INFY"].tolist() == [619.275] * 3 + [1238.55] * 2
    assert provider.raw_closes(["INFY"])["INFY"].tolist() == [1238.55] * 5
    assert len(BarStore(folder, synthetic=False).read("1d")) == 10


async def test_nothing_is_fetched_before_the_terms_are_checked(
    connect: Connect, exchange: Exchange, tmp_path: Path
) -> None:
    async with connect(market_data_dir=tmp_path / "prices") as client:
        view = (await client.patch(NSE, json={"revision": 0, "enabled": True})).json()
        assert view["enabled"] and not client.services.integrations.is_on("nse_prices")
        tried = (await client.post(f"{NSE}/test", json={})).json()
        assert not tried["ok"] and "terms" in tried["detail"]
        assert exchange.asked == []
        body = {"revision": 1, "settings": {"terms_checked": True}}
        assert (await client.patch(NSE, json=body)).status_code == 200
        assert client.services.integrations.is_on("nse_prices")
        sources = (await client.get("/api/v1/data/status")).json()["sources"]
        assert [(s["source"], s["on_screen"]) for s in sources] == [
            ("sample", False),
            ("nse", False),
        ]


@pytest.mark.parametrize(
    ("chosen", "on"),
    [
        ({"market_provider": "bhavcopy"}, True),
        ({"market_provider": "bhavcopy", "market_sync": False}, False),
        ({"market_provider": "synthetic"}, False),
    ],
)
def test_nse_prices_on_the_screens_are_also_collected(chosen: dict[str, Any], on: bool) -> None:
    env = Settings(**chosen)
    assert nse_prices.SPEC.on_by_default(env) is on
    assert nse_prices.SPEC.defaults is not None
    assert nse_prices.SPEC.defaults(env).terms_checked is on


async def test_a_load_can_be_stopped_and_asked_for_again(
    connect: Connect, exchange: Exchange, tmp_path: Path
) -> None:
    async with connect(market_data_dir=tmp_path / "prices", daily_prices="nse") as client:
        load = (await client.post(LOADS, json=ASK)).json()
        stopped = (await client.post(f"{LOADS}/{load['id']}/cancel")).json()
        assert stopped["status"] == "cancelled"
        assert (await client.post(LOADS, json=ASK)).json()["status"] == "queued"
        assert (await client.post(f"{LOADS}/other/cancel")).status_code == 404
        actions = [e["action"] for e in (await client.get("/api/v1/audit")).json()["entries"]]
        assert actions[:3] == ["prices.load", "prices.load_cancel", "prices.load"]


@pytest.mark.parametrize(
    "wrong",
    [
        {"end": "2099-01-01"},
        {"start": "2026-12-18", "end": "2026-12-14"},
        {"start": "2026-12-25", "end": "2026-12-27"},
        {"start": "2001-01-01"},
        {"source": "bse", "start": "2023-01-02"},
        {"source": "lse"},
    ],
)
async def test_days_that_make_no_sense_are_refused(connect: Connect, wrong: dict[str, str]) -> None:
    async with connect(daily_prices="nse,bse") as client:
        assert (await client.post(LOADS, json=ASK | wrong)).status_code == 422


async def test_splits_are_left_alone_when_the_admin_turned_them_off(
    connect: Connect, exchange: Exchange, tmp_path: Path
) -> None:
    async with connect(market_data_dir=tmp_path / "prices", daily_prices="nse") as client:
        body = {"revision": 0, "settings": {"share_actions": False}}
        assert (await client.patch(NSE, json=body)).status_code == 200
        chosen = client.services.integrations.settings("nse_prices", nse_prices.NsePriceSettings)
        assert not chosen.share_actions
        await client.post(LOADS, json=ASK)
        queue = JobQueue(client.services.sessions)

        async def finished() -> bool:
            job = await queue.get(f"nse_actions:{FROM}:{TO}")
            return job is not None and job.status is JobStatus.DONE

        await work(client.services, finished)
        assert not (tmp_path / "prices" / "actions").exists()
