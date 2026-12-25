"""Alerts on real daily prices: the worker checks them once an evening, and the API sends them."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import httpx
import numpy as np
import pandas as pd
import pytest
from api_support import Client, until
from harness.calendar import IST, SessionCalendar
from harness.domain import DataMeta, Instrument
from harness.market import FIELDS, Panel, ShareAction, _FrameProvider
from harness.tools import ToolError
from harness_api.alert_storage import open_home
from harness_api.app import create_app
from harness_api.context import FIRST_ORGANISATION
from harness_api.services import Overrides
from harness_api.settings import Settings
from harness_api.worker.jobs import all_jobs, daily_alerts
from harness_api.worker.jobs.daily_alerts import KIND, DailyAlerts
from harness_api.worker.queue import JobQueue
from harness_api.worker.runner import Failed, NotYet, Run
from harness_market import AnnouncementStore
from harness_market.announcement_sync import load_announcements

DAY = date(2026, 12, 23)
EVENING = datetime(2026, 12, 23, 18, 30, tzinfo=IST)
NEXT_MORNING = datetime(2026, 12, 24, 8, tzinfo=IST)
"""Still before the next open. A file that a test writes counts from the end of its day."""
STOCK = "NSE:TESTCO"
ABOVE = {"kind": "price_level", "side": "above", "level": 100}


class Prices(_FrameProvider):
    """A fixed panel that counts as real prices: TESTCO closes at 99 until ``DAY``, then at 101."""

    name = "fixed"
    synthetic = False

    def __init__(self) -> None:
        days = pd.DatetimeIndex(list(SessionCalendar().sessions(date(2026, 11, 2), DAY)))
        price = np.full(len(days), 99.0)
        price[-1] = 101.0
        volume = np.full(len(days), 1000.0)
        volume[-1] = 5000.0
        frame = {field: pd.DataFrame({"TESTCO": price, "QUIET": 50.0}, days) for field in FIELDS}
        frame["volume"] = pd.DataFrame({"TESTCO": volume, "QUIET": 1000.0}, days)
        self.frame: Panel = frame
        self.actions: list[ShareAction] = []

    def add(self, day: date, price: float, volume: float = 1000.0) -> None:
        for field in FIELDS:
            value = volume if field == "volume" else price
            self.frame[field].loc[pd.Timestamp(day)] = [value, 1000.0]

    def drop(self, day: date) -> None:
        self.frame = {f: rows.drop(pd.Timestamp(day)) for f, rows in self.frame.items()}

    def _panel(self) -> Panel:
        return self.frame

    def meta(self) -> DataMeta:
        return DataMeta(source="Fixed prices", as_of=DAY, adjusted=True, synthetic=False, issues=[])

    def instruments(self) -> list[Instrument]:
        return [Instrument(symbol=s, name=s, sector="") for s in ("TESTCO", "QUIET")]

    def share_actions(self, symbols: list[str], start: date, end: date) -> list[ShareAction]:
        return [a for a in self.actions if a.symbol in symbols and start <= a.ex_date <= end]


@pytest.fixture
def prices() -> Prices:
    return Prices()


Start = Callable[[], Any]


@pytest.fixture
def start(prices: Prices, database_url: str) -> Start:
    @asynccontextmanager
    async def app() -> AsyncIterator[Client]:
        made = create_app(
            Settings(database_url=database_url, live_sample_ticks_per_second=0),
            Overrides(provider=prices, clock=lambda: EVENING, warm_up=False),
        )
        async with (
            made.router.lifespan_context(made),
            Client(transport=httpx.ASGITransport(made), base_url="http://localhost") as client,
        ):
            client.services = made.state.services
            yield client

    return app


class FakeRun:
    def __init__(self, day: date) -> None:
        self.payload = {"day": day.isoformat()}
        self.saved: dict[str, Any] = {}

    async def save(self, progress: dict[str, Any]) -> None:
        self.saved = progress


async def check(
    client: Client,
    day: date = DAY,
    now: datetime | None = None,
    *,
    wait: bool = False,
    organisations: tuple[str, ...] = (FIRST_ORGANISATION,),
) -> dict[str, Any]:
    now = now or datetime.combine(day, EVENING.time(), IST)

    async def active() -> tuple[str, ...]:
        return organisations

    services = client.services
    job = DailyAlerts(
        lambda: open_home(
            services.settings.database_url.get_secret_value(), services.settings.monitoring_db
        ),
        services.provider,
        AnnouncementStore(clock=lambda: now),
        active,
        wait=wait,
        clock=lambda: now,
    )
    run = FakeRun(day)
    await job.functions()[KIND](cast("Run", run))
    return run.saved


async def call(client: Client, tool: str, /, **arguments: Any) -> dict[str, Any]:
    reply = await client.post(f"/api/v1/tools/{tool}", json={"arguments": arguments})
    assert reply.status_code == 200, reply.text
    data: dict[str, Any] = reply.json()["data"]
    return data


async def alert(client: Client, trigger: dict[str, Any], **fields: Any) -> dict[str, Any]:
    made = {"name": "Mine", "instrument_id": STOCK, "trigger": trigger, **fields}
    return dict((await call(client, "create_alert", **made))["alert"])


def told(client: Client) -> list[tuple[str, str]]:
    """What fired, oldest first."""
    alerts = client.services.alerts
    assert alerts is not None
    return [(f.title, f.body) for f in reversed(alerts.service.alerts.firings())]


def nse_says(*subjects: str, symbol: str = "TESTCO") -> Callable[[str], bytes]:
    rows = [{"symbol": symbol, "category": "Updates", "subject": text} for text in subjects]
    return lambda _: json.dumps(rows).encode()


async def test_a_crossed_level_becomes_one_message_with_the_days_news(start: Start) -> None:
    load_announcements(DAY, fetch=nse_says("Wins an order", "Wins an order", "Board meets"))
    load_announcements(date(2026, 12, 22), fetch=nse_says("Said a day before"))
    async with start() as client:
        made = await alert(client, ABOVE)
        assert await check(client, now=NEXT_MORNING) == {"status": "ok", "fired": 1}

        async def came() -> bool:
            return bool((await call(client, "list_notifications"))["notifications"])

        await until(came, 20)  # the API sends what the job wrote
        (message,) = (await call(client, "list_notifications"))["notifications"]
        assert message["title"] == (
            "TESTCO is at ₹101.00, at or above ₹100.00 (close of 23 Dec 2026)"
        )
        lines = message["body"].splitlines()
        assert lines[0] == "Checked once, on the close of 23 Dec 2026. Source: Fixed prices."
        assert "may or may not be the reason" in lines[1]
        assert sorted(lines[2:4]) == ["- Updates: Board meets", "- Updates: Wins an order"]
        assert lines[4:] == ["Alert: Mine"]
        assert not message["is_sample"]
        (kept,) = (await call(client, "list_alerts"))["alerts"]
        assert (kept["id"], kept["status"]) == (made["id"], "done")

        assert await check(client) == {"status": "ok", "fired": 0}
        assert len(told(client)) == 1


async def test_the_same_rule_fires_once_a_day(start: Start, prices: Prices) -> None:
    async with start() as client:
        up = {"kind": "percent_move", "direction": "up", "pct": 2}
        volume = {"kind": "volume_jump", "multiple": 4, "interval": "1d"}
        for trigger in (up, volume):
            await alert(client, trigger, repeat="every")
        assert (await check(client))["fired"] == 2
        assert (await check(client))["fired"] == 0
        prices.add(date(2026, 12, 24), 105)
        assert (await check(client, date(2026, 12, 24)))["fired"] == 1
        assert (await check(client, date(2026, 12, 24)))["fired"] == 0
        titles = [title for title, _ in told(client)]
        assert sorted(titles) == [
            "TESTCO is up 2.02% from the previous close, at ₹101.00 (close of 23 Dec 2026)",
            "TESTCO is up 3.96% from the previous close, at ₹105.00 (close of 24 Dec 2026)",
            "TESTCO traded 5,000 shares, 5.0 times the average of the 20 sessions before"
            " (close of 23 Dec 2026)",
        ]


async def test_old_prices_raise_none(start: Start, prices: Prices) -> None:
    async with start() as client:
        await alert(client, ABOVE)
        # The file of the 24th has not come, and TESTCO still shows the 101 of the 23rd.
        with pytest.raises(NotYet, match="not there yet") as waits:
            await check(client, date(2026, 12, 24))
        assert waits.value.wait == timedelta(minutes=5)
        # The next session, after Christmas and the weekend, has opened.
        with pytest.raises(Failed, match="has opened"):
            await check(client, date(2026, 12, 24), datetime(2026, 12, 28, 9, 15, tzinfo=IST))
        # The file came, but this stock did not trade.
        prices.add(date(2026, 12, 24), 101, 0)
        assert (await check(client, date(2026, 12, 24)))["fired"] == 0
        assert told(client) == []


async def test_nothing_loaded_at_all_is_waited_for(
    start: Start, prices: Prices, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with start() as client:

        def none() -> Panel:
            raise ToolError("No NSE prices are loaded yet.")

        monkeypatch.setattr(prices, "_panel", none)
        with pytest.raises(NotYet, match="not there yet"):
            await check(client)


async def test_a_store_with_no_stock_is_waited_for(
    start: Start, prices: Prices, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with start() as client:
        monkeypatch.setattr(prices, "instruments", lambda: [])
        with pytest.raises(NotYet, match="not there yet"):
            await check(client)


async def test_a_missing_session_never_makes_a_days_move(start: Start, prices: Prices) -> None:
    prices.drop(date(2026, 12, 22))
    async with start() as client:
        await alert(client, {"kind": "percent_move", "direction": "up", "pct": 1})
        await alert(client, ABOVE)
        assert (await check(client))["fired"] == 1
        assert "at or above" in told(client)[0][0]


async def test_an_alert_waits_a_while_for_the_announcements(start: Start) -> None:
    async with start() as client:
        await alert(client, ABOVE)
        with pytest.raises(NotYet, match="announcements"):
            await check(client, wait=True)
        assert told(client) == []
        late = EVENING.replace(hour=21, minute=0)
        assert (await check(client, now=late, wait=True))["fired"] == 1
        # And the made-up announcements never meet real prices.
        assert "announcements of 23 Dec 2026 were not loaded" in told(client)[0][1]


async def test_the_text_is_short_and_says_when_there_is_no_news(start: Start) -> None:
    load_announcements(DAY, fetch=nse_says("x" * 900, "two", "three", "four", "five"))
    async with start() as client:
        await alert(client, ABOVE)
        quiet = {"kind": "price_level", "side": "below", "level": 60}
        await alert(client, quiet, instrument_id="NSE:QUIET")
        await check(client, now=NEXT_MORNING)
        texts = dict(told(client))
        (busy,) = [text for title, text in texts.items() if title.startswith("TESTCO")]
        assert "- and 2 more" in busy
        assert max(map(len, busy.splitlines())) <= 202
        (calm,) = [text for title, text in texts.items() if title.startswith("QUIET")]
        assert "No announcement of the company was found for 23 Dec 2026." in calm


async def test_a_split_is_named(start: Start, prices: Prices) -> None:
    prices.actions = [ShareAction(symbol="TESTCO", ex_date=DAY, ratio=5)]
    async with start() as client:
        await alert(client, ABOVE)
        await check(client)
        assert "1 share became 5." in told(client)[0][1]


async def test_a_stock_without_prices_costs_the_others_nothing(start: Start) -> None:
    async with start() as client:
        await alert(client, ABOVE, instrument_id="NSE:GONE")
        await alert(client, ABOVE)
        assert (await check(client))["fired"] == 1


async def test_each_organisation_has_its_own_file(
    start: Start, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with start() as client:
        await alert(client, ABOVE)
        db: Path = client.services.settings.monitoring_db
        assert (await check(client, organisations=("nobody-yet",)))["fired"] == 0
        assert not (db.parent / "monitoring-nobody-yet.db").exists()

        (db.parent / "monitoring-broken.db").write_bytes(b"not a database" * 100)
        with pytest.raises(RuntimeError, match="1 organisations"):  # the queue tries it again
            await check(client, organisations=("broken", FIRST_ORGANISATION))
        assert len(told(client)) == 1, "the other one has its alert"


async def test_the_server_takes_what_a_close_can_answer(start: Start) -> None:
    async with start() as client:
        services = (await client.get("/api/v1/services")).json()["services"]
        (found,) = [s for s in services if s["name"] == "monitoring"]
        assert (found["health"], "once" in found["detail"]) == ("ok", True)
        for trigger, why in (
            ({"kind": "stale_feed"}, "live prices"),
            ({"kind": "volume_jump", "multiple": 3}, "interval 1d"),
        ):
            made = {"name": "x", "instrument_id": STOCK, "trigger": trigger}
            reply = await client.post("/api/v1/tools/create_alert", json={"arguments": made})
            assert reply.status_code == 400
            assert why in reply.json()["error"]["message"]


async def test_the_worker_plans_it_for_real_prices_only(start: Start, client: Client) -> None:
    functions, _ = all_jobs(client.services, JobQueue(client.services.sessions))
    assert KIND not in functions, "sample prices are live"
    async with start() as real:
        functions, plans = all_jobs(real.services, JobQueue(real.services.sessions))
        assert KIND in functions
        (plan,) = [p for p in plans if getattr(p, "__self__", None).__class__ is DailyAlerts]
        (job,) = cast("Any", plan(EVENING))
        assert (job.key, job.run_after) == (
            "daily_alerts:2026-12-23",
            datetime(2026, 12, 23, 18, tzinfo=IST),
        )
        assert cast("Any", plan(datetime(2026, 12, 28, 9, 14, tzinfo=IST)))[0].key.endswith("-24")
        assert plan(datetime(2026, 12, 28, 9, 15, tzinfo=IST)) == []


async def test_the_job_of_the_app_reads_the_apps_own_file(start: Start) -> None:
    async with start() as client:
        await alert(client, ABOVE)
        job = daily_alerts.nightly_alerts(client.services, lambda: EVENING)
        run = FakeRun(DAY)
        await job.functions()[KIND](cast("Run", run))
        assert run.saved == {"status": "ok", "fired": 1}
