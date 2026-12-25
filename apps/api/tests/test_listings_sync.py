"""The list of shares from a file or a download to the table, on SQLite and on PostgreSQL.

Every share and file here is made up.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import shutil
from collections.abc import AsyncIterator
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from api_support import Client, Connect
from harness.calendar import IST
from harness_api.db import (
    ListingRow,
    ListingSyncRow,
    Sessions,
    create_engine,
    create_sessions,
    migrate,
)
from harness_api.listings import __main__ as command
from harness_api.listings import job, sync
from harness_api.prices import price_provider
from harness_api.settings import Settings
from harness_api.worker.queue import JobQueue, JobStatus
from harness_api.worker.runner import JobRunner
from harness_market import BarStore, InstrumentId, TimeBar
from harness_market.listings import ListedShare, ShareList
from job_support import ended
from sqlalchemy import select

DAY = datetime(2026, 12, 21, 7, 30, tzinfo=IST)  # a Monday
STOCK_LIST = "/api/v1/integrations/stock_list"


def later(days: int) -> datetime:
    return DAY + timedelta(days=days)


@pytest.fixture(autouse=True)
def small_lists(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sync, "MINIMUM", {"NSE": 2, "BSE": 2})


@pytest.fixture
async def sessions(database_url: str, migrated: Path) -> AsyncIterator[Sessions]:
    if database_url.startswith("sqlite"):  # a copy of a migrated file takes no time
        file = Path(database_url.removeprefix("sqlite+aiosqlite:///"))
        file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(migrated, file)
    engine = create_engine(database_url)
    await migrate(engine)
    yield create_sessions(engine)
    await engine.dispose()


def isin(number: int) -> str:
    return f"INE{number:04d}01{number % 1000:03d}"  # characters 8 and 9 say: a share


def share(
    ticker: str, number: int, *, exchange: str = "NSE", code: str | None = None, name: str = ""
) -> ListedShare:
    return ListedShare(
        exchange, ticker, code, isin(number), name or f"{ticker} Invented Ltd", "EQ", "main"
    )


def listed(*shares: ListedShare, exchange: str = "NSE") -> ShareList:
    return ShareList(exchange, "upstox", DAY.date(), list(shares))


def filler(count: int = 40) -> list[ListedShare]:
    """Enough others, so that one share fewer is no shrunken file."""
    return [share(f"FILL{n}", 1000 + n) for n in range(count)]


async def rows(sessions: Sessions, exchange: str = "NSE") -> dict[str, ListingRow]:
    query = select(ListingRow).where(ListingRow.exchange == exchange)
    async with sessions() as session:
        found = await session.scalars(query.order_by(ListingRow.last_seen))
        return {row.symbol: row for row in found}


async def syncs(sessions: Sessions) -> list[ListingSyncRow]:
    async with sessions() as session:
        return list(await session.scalars(select(ListingSyncRow).order_by(ListingSyncRow.id)))


async def test_a_first_list_is_added_and_a_second_run_adds_nothing(sessions: Sessions) -> None:
    first = listed(share("ALPHA", 1), share("BETA", 2))
    report = await sync.take(sessions, first, now=DAY)
    assert report.refused is None and report.counts["new"] == 2 and not report.changes
    before = await rows(sessions)
    again = await sync.take(sessions, first, now=DAY + timedelta(hours=1))
    assert again.counts["new"] == again.counts["renamed"] == 0
    after = await rows(sessions)
    assert {s: r.id for s, r in after.items()} == {s: r.id for s, r in before.items()}
    assert [s.result for s in await syncs(sessions)] == ["ok", "ok"]


async def test_a_new_ticker_keeps_the_row_and_remembers_the_old_one(sessions: Sessions) -> None:
    await sync.take(sessions, listed(share("ALPHA", 1), share("BETA", 2)), now=DAY)
    old = (await rows(sessions))["ALPHA"].id
    report = await sync.take(sessions, listed(share("ALFA", 1), share("BETA", 2)), now=later(1))
    assert report.counts["renamed"] == 1 and report.counts["new"] == 0
    row = (await rows(sessions))["ALFA"]
    assert (row.id, row.ticker, row.old_tickers) == (old, "ALFA", ["ALPHA"])


async def test_a_split_changes_the_isin_and_keeps_the_row(sessions: Sessions) -> None:
    await sync.take(sessions, listed(share("ALPHA", 1), share("BETA", 2)), now=DAY)
    old = (await rows(sessions))["ALPHA"].id
    report = await sync.take(sessions, listed(share("ALPHA", 9), share("BETA", 2)), now=later(1))
    assert report.counts["new_isin"] == 1 and report.counts["new"] == 0
    row = (await rows(sessions))["ALPHA"]
    assert (row.id, row.isin) == (old, isin(9))
    assert report.review == [], "a split is the same company"


async def test_a_ticker_with_a_new_isin_and_name_keeps_the_row_and_is_named(
    sessions: Sessions,
) -> None:
    await sync.take(sessions, listed(share("ALPHA", 1), share("BETA", 2)), now=DAY)
    taken = listed(share("ALPHA", 9, name="Omega Invented Ltd"), share("BETA", 2))
    report = await sync.take(sessions, taken, now=later(1))
    assert report.counts["review"] == 1 and "another company" in report.review[0]
    assert (await syncs(sessions))[-1].detail == report.review[0]


async def test_ticker_and_isin_both_changed_is_named_and_not_merged(sessions: Sessions) -> None:
    await sync.take(
        sessions, listed(share("ALPHA", 1, name="Alpha Ltd"), share("BETA", 2), *filler()), now=DAY
    )
    report = await sync.take(
        sessions,
        listed(share("OMEGA", 9, name="Alpha Ltd"), share("BETA", 2), *filler()),
        now=later(1),
    )
    assert len(report.review) == 1 and "ALPHA and OMEGA" in report.review[0]
    found = await rows(sessions)
    assert found["ALPHA"].id != found["OMEGA"].id
    assert (found["ALPHA"].missed_syncs, found["OMEGA"].old_tickers) == (1, [])
    assert (await syncs(sessions))[-1].detail == report.review[0]


async def test_five_days_of_absence_delist_a_share_and_two_runs_are_one_day(
    sessions: Sessions,
) -> None:
    everyone, gone = listed(share("ALPHA", 1), *filler()), listed(*filler())
    await sync.take(sessions, everyone, now=DAY)
    for day in range(1, 5):
        await sync.take(sessions, gone, now=later(day))
        await sync.take(sessions, gone, now=later(day) + timedelta(hours=2))
    row = (await rows(sessions))["ALPHA"]
    assert (row.status, row.missed_syncs) == ("listed", 4)
    report = await sync.take(sessions, gone, now=later(5))
    assert report.counts["delisted"] == 1
    assert (await rows(sessions))["ALPHA"].status == "delisted"
    report = await sync.take(sessions, everyone, now=later(6))
    assert report.counts["relisted"] == 1
    row = (await rows(sessions))["ALPHA"]
    assert (row.status, row.missed_syncs) == ("listed", 0)


async def test_a_shrunken_file_is_refused_and_the_last_list_stays(sessions: Sessions) -> None:
    await sync.take(sessions, listed(*filler(40)), now=DAY)
    report = await sync.take(sessions, listed(*filler(37)), now=later(1))
    assert report.refused and "37" in report.refused and "40" in report.refused
    assert all(row.missed_syncs == 0 for row in (await rows(sessions)).values())
    assert [s.result for s in await syncs(sessions)] == ["ok", "refused"]
    assert (await sync.take(sessions, listed(*filler(38)), now=later(1))).refused is None


async def test_a_first_list_that_is_cut_short_is_refused(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sync, "MINIMUM", {"NSE": 1500, "BSE": 2500})
    report = await sync.take(sessions, listed(*filler(1499)), now=DAY)
    assert report.refused and "1500" in report.refused
    assert await rows(sessions) == {}


async def test_a_web_page_is_refused_and_noted(sessions: Sessions) -> None:
    report = await sync.from_upstox(
        sessions, "NSE", fetch=lambda url: b"<html>Access denied</html>", now=DAY
    )
    assert report.refused
    (noted,) = await syncs(sessions)
    assert (noted.exchange, noted.result) == ("NSE", "refused") and noted.detail
    assert await rows(sessions) == {}


async def test_a_bse_share_without_a_usable_ticker_goes_by_its_scrip_code(
    sessions: Sessions,
) -> None:
    both = listed(
        share("TWIN", 1, exchange="BSE", code="500001"),
        share("TWIN", 2, exchange="BSE", code="500002"),
        share("SOLO", 3, exchange="BSE", code="500003"),
        exchange="BSE",
    )
    await sync.take(sessions, both, now=DAY)
    found = await rows(sessions, "BSE")
    assert sorted(found) == ["BSE:500001", "BSE:500002", "BSE:SOLO"]
    assert found["BSE:500001"].scrip_code == "500001"
    await sync.take(sessions, both, now=later(1))
    assert sorted(await rows(sessions, "BSE")) == sorted(found)


async def test_a_dry_run_writes_nothing(sessions: Sessions) -> None:
    await sync.take(sessions, listed(share("ALPHA", 1), share("BETA", 2)), now=DAY)
    changed = listed(share("ALFA", 1), share("BETA", 2), share("GAMMA", 3))
    report = await sync.take(sessions, changed, dry_run=True, now=later(1))
    assert report.counts["new"] == report.counts["renamed"] == 1
    assert "renamed ALPHA to ALFA" in report.changes
    assert sorted(await rows(sessions)) == ["ALPHA", "BETA"]
    assert len(await syncs(sessions)) == 1


async def test_a_sync_gives_names_and_adds_no_priced_stock(
    sessions: Sessions, tmp_path: Path
) -> None:
    folder = tmp_path / "prices"
    price = Decimal(100)
    start = datetime(2026, 12, 18, 9, 15, tzinfo=IST)
    bar = TimeBar(InstrumentId("NSE:ALPHA"), "1d", start, price, price, price, price, 10, "test")
    BarStore(folder, synthetic=False).write([bar])
    provider = price_provider("bhavcopy", folder)
    assert [(i.symbol, i.name) for i in provider.instruments()] == [("ALPHA", "")]

    await sync.take(sessions, listed(share("ALPHA", 1), share("BETA", 2)), now=DAY)
    await sync.write_list_names(sessions, folder)
    assert [(i.symbol, i.name, i.isin) for i in provider.instruments()] == [
        ("ALPHA", "ALPHA Invented Ltd", isin(1))
    ]
    assert (folder / "names.csv").is_file() and not (folder / "instruments.csv").exists()


def upstox_file(exchange: str, *tickers: str) -> bytes:
    entries = [
        {
            "segment": f"{exchange}_EQ",
            "instrument_type": "EQ" if exchange == "NSE" else "A",
            "trading_symbol": ticker,
            "name": f"{ticker} Invented Ltd",
            "isin": isin(number),
            "exchange_token": str(500000 + number),
        }
        for number, ticker in enumerate(tickers, 1)
    ]
    return gzip.compress(json.dumps(entries).encode())


async def test_the_command_takes_saved_files(
    database_url: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    saved = tmp_path / "NSE.json.gz"
    saved.write_bytes(upstox_file("NSE", "ALPHA", "BETA"))
    settings = Settings(database_url=database_url, market_data_dir=tmp_path / "prices")
    assert await command.sync(settings, [saved], dry_run=True) == 0
    assert "A dry run" in capsys.readouterr().out
    assert not (tmp_path / "prices" / "names.csv").exists()
    assert await command.sync(settings, [saved], dry_run=False) == 0
    assert "NSE: shares 2, new 2" in capsys.readouterr().out
    assert "ALPHA" in (tmp_path / "prices" / "names.csv").read_text()
    saved.write_bytes(b"<html>")
    assert await command.sync(settings, [saved], dry_run=False) == 1


def test_the_job_is_queued_at_half_past_seven_on_weekdays() -> None:
    (queued,) = job.plan(DAY.replace(hour=1))
    assert (queued.key, queued.run_after) == ("stock_list:2026-12-21", DAY)
    assert not list(job.plan(later(5)))  # a Saturday


async def _run_job(client: Client, folder: Path, fetch: Any) -> Any:
    queue = JobQueue(client.services.sessions)
    wanted = job.plan(DAY)
    await queue.add(*wanted)
    run = job.collect(client.services.sessions, folder, fetch)
    stop = asyncio.Event()
    runner = JobRunner(queue, {job.KIND: run}, poll_seconds=0.02)
    working = asyncio.create_task(runner.work(stop))
    try:
        return await ended(queue, f"{job.KIND}:{date(2026, 12, 21)}")
    finally:
        stop.set()
        await working


async def test_the_job_takes_both_lists(client: Client, tmp_path: Path) -> None:
    files = {
        "NSE": upstox_file("NSE", "ALPHA", "BETA"),
        "BSE": upstox_file("BSE", "ALPHA", "GAMMA"),
    }

    def fetch(url: str) -> bytes:
        return files["BSE" if "BSE" in url else "NSE"]

    done = await _run_job(client, tmp_path / "prices", fetch)
    assert done.status is JobStatus.DONE
    assert done.progress["BSE"]["new"] == 2 and not done.progress["refused"]
    assert sorted(await rows(client.services.sessions, "BSE")) == ["BSE:ALPHA", "BSE:GAMMA"]
    assert (tmp_path / "prices" / "names.csv").is_file()


async def test_one_refused_list_fails_the_job_and_keeps_the_other(
    client: Client, tmp_path: Path
) -> None:
    def fetch(url: str) -> bytes:
        if "BSE" in url:
            raise httpx.ConnectError("no network")
        return upstox_file("NSE", "ALPHA", "BETA")

    queue = JobQueue(client.services.sessions)
    await queue.add(*job.plan(DAY))
    run = job.collect(client.services.sessions, tmp_path, fetch)
    with pytest.raises(ConnectionError):
        await run(_Saved())
    assert sorted(await rows(client.services.sessions)) == ["ALPHA", "BETA"]
    assert [(s.exchange, s.result) for s in await syncs(client.services.sessions)] == [
        ("NSE", "ok"),
        ("BSE", "refused"),
    ]


class _Saved:
    """A run that only takes what the job saves."""

    async def save(self, progress: Any) -> None:
        self.progress = progress


async def test_the_daily_list_is_off_until_the_terms_box_is_ticked(connect: Connect) -> None:
    async with connect() as client:
        assert not client.services.integrations.is_on("stock_list")
        body = {"revision": 0, "enabled": True}
        answer = (await client.patch(STOCK_LIST, json=body)).json()
        assert not client.services.integrations.is_on("stock_list"), answer
        body = {"revision": answer["revision"], "enabled": True}
        body["settings"] = {"terms_checked": True}
        assert (await client.patch(STOCK_LIST, json=body)).status_code == 200
        assert client.services.integrations.is_on("stock_list")
