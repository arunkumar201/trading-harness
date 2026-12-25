"""The jobs that keep daily prices complete, on SQLite and on PostgreSQL.

uv run --all-packages pytest apps/api -k jobs -m integration
"""

from __future__ import annotations

import asyncio
import os
import signal
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from api_support import Client
from harness.calendar import IST
from harness_api.data_status import daily_status, trading_days
from harness_api.db import create_engine, create_sessions
from harness_api.settings import Settings
from harness_api.worker.backfill import ask
from harness_api.worker.jobs.ingest import (
    LATE,
    DailyPrices,
    DailySource,
    backfill_job,
    daily_source,
)
from harness_api.worker.queue import JobQueue, JobStatus
from harness_api.worker.runner import JobRunner
from harness_api.worker.scheduler import Scheduler
from harness_market import BarStore
from harness_market.providers import NseDailySource
from job_support import FakeClock, MakeQueue, ended, until

MONDAY = date(2026, 12, 21)
HEADER = (
    "TradDt,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,"
    "TtlTradgVol"
)

# A worker of its own, to kill. It takes a moment for each day, like a download.
WORKER = """
import asyncio, sys, time
from datetime import date
from pathlib import Path
from harness.market import SyntheticProvider
from harness_api.db import create_engine, create_sessions
from harness_api.worker.jobs.ingest import DailyPrices, sample_source
from harness_api.worker.queue import JobQueue
from harness_api.worker.runner import JobRunner
from harness_market.providers import SampleSource
from dataclasses import replace

source = sample_source(Path(sys.argv[2]), SampleSource(SyntheticProvider(end=date(2026, 12, 18))))

def slow(day):
    print(day, flush=True)
    time.sleep(0.05)
    return source.fetch(day)

async def main():
    sessions = create_sessions(create_engine(sys.argv[1]))
    queue = JobQueue(sessions, lease_seconds=2)
    prices = DailyPrices(replace(source, fetch=slow), queue, sessions)
    await JobRunner(queue, prices.functions(), poll_seconds=0.1).work(asyncio.Event())

asyncio.run(main())
"""


class Exchange:
    """NSE's files. A day has one once a test publishes it."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.asked: list[str] = []
        self.down = False

    def publish(self, *days: date, bad_row: bool = False) -> None:
        for day in days:
            rows = [
                HEADER,
                f"{day},STK,500209,INE009A01021,INFY,EQ,1234.05,1240.10,1230.00,1238.55,1000",
                f"{day},STK,532540,INE467B01029,TCS,EQ,3000,3010,2990,3005.5,900",
            ]
            if bad_row:
                rows.append(f"{day},STK,1,INE000A01001,HIGHLOW,EQ,10,9,9,10,5")
            self.files[f"{day:%Y%m%d}"] = "\n".join(rows).encode()

    def __call__(self, url: str) -> bytes:
        if self.down:
            raise httpx.ConnectError("no route")
        day = url.split("_0_0_0_")[1][:8]
        self.asked.append(day)
        if day not in self.files:
            raise FileNotFoundError(url)
        return self.files[day]


class Desk:
    """One source with its store, and as many workers as a test starts. Time is the test's."""

    def __init__(self, url: str, folder: Path, make_queue: MakeQueue) -> None:
        self.clock = FakeClock()
        self.exchange = Exchange()
        self.folder = folder
        self.store = BarStore(folder, synthetic=False)
        self.engine = create_engine(url)
        self.sessions = create_sessions(self.engine)
        self._make_queue = make_queue
        self.queue = make_queue(clock=self.clock)
        self.stop = asyncio.Event()
        self.workers: list[asyncio.Task[None]] = []

    def at(self, day: date, hour: int, minute: int = 0) -> None:
        self.clock.now = datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST)

    def prices(self, queue: JobQueue) -> DailyPrices:
        files = NseDailySource(self.exchange, delay=0, clock=self.clock)
        # A store of its own, like the one in another process.
        source = DailySource("nse", files.name, BarStore(self.folder, synthetic=False), files.day)
        return DailyPrices(source, queue, self.sessions, clock=self.clock)

    def start_worker(self) -> None:
        queue = self._make_queue(clock=self.clock)
        runner = JobRunner(queue, self.prices(queue).functions(), poll_seconds=0.02)
        self.workers.append(asyncio.create_task(runner.work(self.stop)))

    async def plan(self) -> int:
        return await Scheduler(self.queue, [self.prices(self.queue).plan], clock=self.clock).look()

    async def close(self) -> None:
        self.stop.set()
        await asyncio.gather(*self.workers)
        await self.engine.dispose()

    async def waits(self, key: str, error: str) -> None:
        """Until the job has looked and waits for its next look."""

        async def check() -> bool:
            job = await self.queue.get(key)
            return (
                job is not None
                and job.status is JobStatus.QUEUED
                and job.run_after > self.clock.now
                and error in str(job.error)
            )

        await until(check)

    async def rests(self, key: str) -> None:
        """Until the job has ended or waits. Moving the clock during a look loses the next one."""

        async def check() -> bool:
            job = await self.queue.get(key)
            if job is None or job.status is JobStatus.RUNNING:
                return False
            return job.status is not JobStatus.QUEUED or job.run_after > self.clock.now

        await until(check)

    async def status(self) -> dict[str, Any]:
        (status,) = await daily_status(self.sessions, ["nse"], self.clock.now)
        return status

    def days(self) -> list[date]:
        """The day of each stored bar of INFY, so a repeated one shows."""
        return [
            bar.start.astimezone(IST).date()
            for bar in self.store.read("1d")
            if bar.instrument.symbol == "INFY"
        ]


@pytest.fixture
async def desk(jobs_url: str, tmp_path: Path, make_queue: MakeQueue) -> Any:
    desk = Desk(jobs_url, tmp_path / "market", make_queue)
    yield desk
    await desk.close()


def stop_after(process: subprocess.Popen[str], lines: int) -> None:
    assert process.stdout is not None
    for _ in range(lines):
        assert process.stdout.readline()
    os.kill(process.pid, signal.SIGKILL)
    process.wait()


@pytest.mark.parametrize("fetched", [12, 24])  # in the first batch of 20, and in the second
async def test_a_backfill_killed_halfway_ends_complete(
    jobs_url: str, make_queue: MakeQueue, tmp_path: Path, fetched: int
) -> None:
    days = trading_days("sample", date(2026, 11, 5), date(2026, 12, 18))
    assert len(days) == 30
    job = backfill_job("sample", days[0], days[-1])
    queue, folder = make_queue(), tmp_path / "market"
    await queue.add(job)

    def start() -> subprocess.Popen[str]:
        return subprocess.Popen(  # noqa: S603 - our own command
            [sys.executable, "-c", WORKER, jobs_url, str(folder)],
            stdout=subprocess.PIPE,
            text=True,
        )

    workers = [start()]
    try:
        await asyncio.to_thread(stop_after, workers[0], fetched)
        workers += [start(), start()]
        done = await ended(queue, job.key)
    finally:
        for worker in workers:
            worker.kill()
            worker.wait()
    assert (done.status, done.attempts) == (JobStatus.DONE, 2)
    assert done.progress == {"sessions": 30, "done": 30, "not_ok": 0}

    store = BarStore(folder, synthetic=True, adjusted=True)
    bars = store.read("1d")
    keys = {(bar.instrument, bar.start) for bar in bars}
    assert len(bars) == len(keys) == 30 * 40
    assert sorted({bar.start.astimezone(IST).date() for bar in bars}) == days
    store.verify()


async def test_the_same_key_gives_the_same_dataset_version(desk: Desk) -> None:
    days = trading_days("nse", date(2026, 12, 14), MONDAY)
    desk.exchange.publish(*days)
    desk.at(MONDAY, 19)
    desk.start_worker()
    job = backfill_job("nse", days[0], days[-1])
    versions = set()
    for _ in range(2):
        assert await desk.queue.run_again(job)
        assert (await ended(desk.queue, job.key)).status is JobStatus.DONE
        versions.add(desk.store.dataset_version("1d"))
    assert len(versions) == 1
    assert desk.days() == days
    assert len(desk.exchange.asked) == len(days)  # what is complete is not asked for again


async def test_a_daily_job_looks_every_15_minutes_until_the_file_is_there(desk: Desk) -> None:
    key = "nse_daily:2026-12-21"
    desk.exchange.publish(*trading_days("nse", date(2026, 12, 14), date(2026, 12, 18)))
    desk.at(MONDAY, 17, 59)
    await desk.plan()
    desk.start_worker()
    await ended(desk.queue, "nse_daily:2026-12-18")
    assert "20261221" not in desk.exchange.asked  # not before 18:00

    desk.at(MONDAY, 18)
    await desk.waits(key, "There is no file yet.")
    desk.exchange.down = True
    desk.clock.forward(minutes=15)
    await desk.waits(key, "ConnectError")
    desk.exchange.down = False
    desk.exchange.publish(MONDAY, bad_row=True)
    desk.clock.forward(minutes=15)
    assert (await ended(desk.queue, key)).progress == {"status": "ok", "rejected_rows": 1}
    assert desk.days()[-1] == MONDAY

    desk.at(date(2026, 12, 22), 8)
    status = await desk.status()
    assert (status["last_complete_session"], status["late"]) == (MONDAY, False)
    assert (status["rows"], status["rejected_rows"], status["gaps"]) == (2, 1, [])
    assert status["rejected"][0]["symbol"] == "HIGHLOW"


async def test_a_file_still_missing_at_8_the_next_day_raises_one_alert(desk: Desk) -> None:
    def alerts() -> float:
        return LATE.labels("nse")._value.get()

    before = alerts()
    earlier = trading_days("nse", date(2026, 12, 14), date(2026, 12, 18))
    desk.exchange.publish(*earlier)
    desk.at(MONDAY, 18)
    await desk.plan()
    desk.start_worker()
    desk.start_worker()
    await desk.waits("nse_daily:2026-12-21", "There is no file yet.")
    # The older sessions were all due as well. Their files are there, so they raise nothing.
    for day in earlier:  # two workers share them, so the last one may end first
        await ended(desk.queue, f"nse_daily:{day}")
        await desk.rests(f"nse_late:{day}")
    desk.clock.forward(minutes=1)
    assert (await ended(desk.queue, "nse_late:2026-12-18")).progress == {"late": False}
    assert alerts() == before
    desk.at(date(2026, 12, 22), 7, 59)
    assert not (await desk.status())["late"]

    desk.at(date(2026, 12, 22), 8)
    assert (await ended(desk.queue, "nse_late:2026-12-21")).progress == {"late": True}
    assert alerts() == before + 1
    status = await desk.status()
    assert status["late"]
    assert status["expected_session"] == MONDAY
    assert [(gap["day"], gap["status"]) for gap in status["gaps"]] == [(MONDAY, "missing")]

    # It goes on looking, and the alert stays a single one.
    await desk.waits("nse_daily:2026-12-21", "There is no file yet.")
    desk.exchange.publish(MONDAY)
    desk.clock.forward(minutes=15)
    assert (await ended(desk.queue, "nse_daily:2026-12-21")).status is JobStatus.DONE
    assert not (await desk.status())["late"]
    assert alerts() == before + 1


async def test_repair_queues_each_missing_session_and_no_holiday(desk: Desk) -> None:
    # 25 December 2026 is a holiday, and the 26th and 27th are a weekend.
    first, last = MONDAY, date(2026, 12, 31)
    days = trading_days("nse", first, last)
    assert date(2026, 12, 25) not in days
    lost = {date(2026, 12, 23), date(2026, 12, 28)}
    desk.exchange.publish(*(day for day in days if day not in lost))
    desk.at(date(2027, 1, 1), 9)
    desk.start_worker()
    job = backfill_job("nse", first, date(2026, 12, 30))
    await desk.queue.add(job)
    assert (await ended(desk.queue, job.key)).progress["not_ok"] == 2
    assert [gap["day"] for gap in (await desk.status())["gaps"]] == [last, *sorted(lost)[::-1]]

    desk.exchange.publish(*lost)
    desk.at(last, 21)
    await desk.plan()
    await ended(desk.queue, "nse_repair:2026-12-31")
    for day in days:
        if day >= date(2026, 12, 24) or day in lost:
            await ended(desk.queue, f"nse_daily:{day}")
    assert desk.days() == days
    desk.at(date(2027, 1, 1), 9)
    assert (await desk.status())["gaps"] == []
    for shut in ("2026-12-25", "2026-12-26", "2026-12-27"):
        for kind in ("daily", "late", "repair"):
            assert await desk.queue.get(f"nse_{kind}:{shut}") is None
        assert shut.replace("-", "") not in desk.exchange.asked


async def test_repair_brings_back_a_session_that_the_store_lost(desk: Desk, tmp_path: Path) -> None:
    days = trading_days("nse", date(2026, 12, 14), MONDAY)
    desk.exchange.publish(*days)
    desk.at(MONDAY, 21)
    await desk.plan()
    desk.start_worker()
    for day in days:
        await ended(desk.queue, f"nse_daily:{day}")
        await ended(desk.queue, f"nse_repair:{day}")
    (tmp_path / "market").rename(tmp_path / "gone")
    desk.at(date(2026, 12, 22), 21)
    desk.exchange.publish(date(2026, 12, 22))
    await desk.plan()
    repair = await ended(desk.queue, "nse_repair:2026-12-22")
    assert repair.progress == {"gaps": len(days), "queued": len(days)}

    async def back() -> bool:
        return set(desk.days()) >= set(days)

    await until(back)


async def test_two_workers_never_fetch_one_session_together(desk: Desk) -> None:
    days = trading_days("nse", date(2026, 12, 14), MONDAY)
    desk.exchange.publish(*days)
    desk.at(MONDAY, 18)
    await asyncio.gather(desk.plan(), desk.plan())
    for _ in range(3):
        desk.start_worker()
    for day in days:
        await ended(desk.queue, f"nse_daily:{day}")
    assert sorted(desk.exchange.asked) == [f"{day:%Y%m%d}" for day in days]
    assert desk.days() == days


async def test_a_damaged_file_is_a_gap_with_its_reason(desk: Desk) -> None:
    desk.exchange.files["20261221"] = b"<html>blocked</html>"
    desk.at(MONDAY, 18)
    desk.start_worker()
    await desk.queue.add(backfill_job("nse", MONDAY, MONDAY))
    await ended(desk.queue, f"nse_backfill:{MONDAY}:{MONDAY}")
    desk.at(date(2026, 12, 22), 9)
    (gap,) = (await desk.status())["gaps"]
    assert gap["status"] == "failed"
    assert "web page" in gap["detail"]


async def test_a_file_without_a_usable_price_is_a_gap(desk: Desk) -> None:
    desk.exchange.files["20261221"] = (
        f"{HEADER}\n{MONDAY},STK,1,INE000A01001,HIGHLOW,EQ,10,9,9,10,5".encode()
    )
    desk.at(MONDAY, 18)
    desk.start_worker()
    job = backfill_job("nse", MONDAY, MONDAY)
    await desk.queue.add(job)
    assert (await ended(desk.queue, job.key)).progress["not_ok"] == 1
    desk.at(date(2026, 12, 22), 9)
    status = await desk.status()
    assert status["last_complete_session"] is None
    assert [(gap["day"], gap["status"]) for gap in status["gaps"]] == [(MONDAY, "failed")]


async def test_a_backfill_that_loses_the_exchange_goes_on_later(desk: Desk) -> None:
    days = trading_days("nse", date(2026, 12, 14), MONDAY)
    desk.exchange.publish(*days)
    desk.exchange.down = True
    desk.at(MONDAY, 19)
    desk.start_worker()
    job = backfill_job("nse", days[0], days[-1])
    await desk.queue.add(job)
    await desk.waits(job.key, "ConnectError")
    assert desk.days() == []
    desk.exchange.down = False
    desk.clock.forward(minutes=1)
    done = await ended(desk.queue, job.key)
    assert done.progress == {"sessions": len(days), "done": len(days), "not_ok": 0}
    assert desk.days() == days


async def test_repair_waits_for_a_backfill(desk: Desk) -> None:
    day = date(2026, 12, 18)
    desk.exchange.down = True  # so the backfill stays unfinished
    desk.at(MONDAY, 21)
    desk.start_worker()
    job = backfill_job("nse", day, day)
    await desk.queue.add(job)
    await desk.waits(job.key, "ConnectError")
    await desk.plan()
    await desk.waits("nse_repair:2026-12-21", "A backfill is not finished yet.")


async def test_a_year_without_a_holiday_list_says_so(desk: Desk) -> None:
    desk.clock.now = datetime(2031, 3, 3, tzinfo=UTC)
    status = await desk.status()
    assert "2031" in status["problem"]
    assert await desk.plan() == 0


async def test_asking_for_a_backfill(jobs_url: str, make_queue: MakeQueue) -> None:
    settings = Settings(database_url=jobs_url, daily_prices="sample")  # type: ignore[arg-type]
    start, end = date(2026, 12, 1), date(2026, 12, 18)
    assert "is queued" in await ask(settings, "sample", start, end)
    assert "already waiting" in await ask(settings, "sample", start, end)
    assert "DAILY_PRICES" in await ask(settings, "nse", start, end)
    assert await make_queue().get("nse_backfill:2026-12-01:2026-12-18") is not None
    with pytest.raises(ValueError, match="no trading day"):
        await ask(settings, "nse", date(2026, 12, 25), date(2026, 12, 27))


async def test_a_backfill_of_nse_also_asks_for_splits_and_bonuses(
    jobs_url: str, make_queue: MakeQueue
) -> None:
    settings = Settings(database_url=jobs_url, daily_prices="sample,bse")  # type: ignore[arg-type]
    start, end = date(2026, 12, 1), date(2026, 12, 18)
    for source in ("sample", "bse"):
        await ask(settings, source, start, end)
    actions = "nse_actions:2026-12-01:2026-12-18"
    assert await make_queue().get(actions) is None  # only NSE has a list of them
    assert "splits and bonuses" in await ask(settings, "nse", start, end)
    job = await make_queue().get(actions)
    assert job is not None
    assert job.payload == {"start": "2026-12-01", "end": "2026-12-18"}


def test_the_sources_are_read_from_one_setting(tmp_path: Path) -> None:
    def sources(text: str) -> list[str]:
        return list(Settings(daily_prices=text).daily_prices)  # type: ignore[arg-type]

    assert Settings().daily_prices == ["sample"]
    assert sources("nse, BSE") == ["nse", "bse"]
    assert sources("none") == []
    for name in ("sample", "nse", "bse"):
        source = daily_source(name, tmp_path)
        assert source.store.synthetic == (name == "sample")


async def test_the_endpoint_lists_each_source(connect: Callable[..., Any]) -> None:
    client: Client
    async with connect(daily_prices="sample,nse") as client:
        body = (await client.get("/api/v1/data/status")).json()
    assert [(row["source"], row["synthetic"]) for row in body["sources"]] == [
        ("sample", True),
        ("nse", False),
    ]
    for row in body["sources"]:
        assert row["last_complete_session"] is None
        assert (row["gaps"], row["rejected_rows"], row["late"]) == ([], 0, True)
