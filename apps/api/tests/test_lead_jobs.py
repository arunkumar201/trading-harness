"""The jobs that load company announcements and save the day's leads."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import partial
from typing import Any, cast

import pytest
from api_support import LAST_SESSION, PROVIDER, Client, Connect
from harness.calendar import IST
from harness.market import Panel, SyntheticProvider
from harness.tools import ToolError
from harness_analysis.leads import Lead, PickLeads, Picks
from harness_api.data_status import ANNOUNCEMENTS, PriceDays, daily_status
from harness_api.services import Overrides
from harness_api.settings import Settings
from harness_api.worker import leads as by_hand
from harness_api.worker.jobs import all_jobs
from harness_api.worker.jobs import announcements as announcement_jobs
from harness_api.worker.jobs.announcements import AnnouncementDays
from harness_api.worker.jobs.leads import KIND, DailyLeads
from harness_api.worker.queue import JobQueue
from harness_api.worker.runner import Failed, JobFunction, NotYet, Run
from harness_market import Announcement, AnnouncementStore
from harness_market.announcement_sync import load_announcements

DAY = LAST_SESSION  # Friday 18 December 2026, the newest session of the test prices
EVENING = datetime(2026, 12, 18, 18, 30, tzinfo=IST)
NEXT_OPEN = datetime(2026, 12, 21, 9, 15, tzinfo=IST)


def at(day: str, time: str = "18:30") -> datetime:
    return datetime.fromisoformat(f"{day}T{time}").replace(tzinfo=IST)


class FakeRun:
    def __init__(self, day: date) -> None:
        self.payload = {"day": day.isoformat()}
        self.saved: dict[str, Any] = {}

    async def save(self, progress: dict[str, Any]) -> None:
        self.saved = progress


async def run(job: JobFunction, day: date = DAY) -> dict[str, Any]:
    fake = FakeRun(day)
    await job(cast("Run", fake))
    return fake.saved


class Rule:
    """Picks the first stock, and keeps what it was given."""

    def __init__(self) -> None:
        self.stocks: list[str] = []
        self.last: date | None = None
        self.announced: list[Announcement] = []

    def __call__(
        self, panel: Panel, day: date, announcements: Sequence[Announcement] = ()
    ) -> Picks:
        close = panel["close"]
        self.stocks, self.announced = list(close.columns), list(announcements)
        self.last = close.index[-1].date()
        price = Decimal(str(close.iloc[-1, 0]))
        lead = Lead(
            instrument_id=f"NSE:{close.columns[0]}",
            rank=1,
            rules=("first",),
            reasons=("It is the first one.",),
            against=("That is no reason.",),
            close=price,
            invalid_below=price / 2,
        )
        return Picks(leads=(lead,))


class RealPrices(SyntheticProvider):
    synthetic = False


REAL = RealPrices(end=DAY)


def leads_job(
    client: Client,
    now: datetime | Callable[[], datetime] = EVENING,
    rule: PickLeads | None = None,
    provider: SyntheticProvider = PROVIDER,
    *,
    wait: bool = False,
) -> DailyLeads:
    clock = now if callable(now) else lambda: now
    return DailyLeads(
        client.services.leads,
        provider,
        AnnouncementStore(clock=clock),
        wait=wait,
        rule=rule or Rule(),
        clock=clock,
    )


async def saved_days(client: Client, *, synthetic: bool = True) -> list[date]:
    return [saved.list.day for saved in await client.services.leads.all(synthetic)]


def test_each_session_gets_one_job_and_a_holiday_none() -> None:
    real = DailyLeads(cast("Any", None), REAL, AnnouncementStore())
    (job,) = real.plan(at("2026-12-24"))
    assert (job.key, job.kind, job.payload) == (
        "leads:2026-12-24",
        KIND,
        {"day": "2026-12-24"},
    )
    assert job.run_after == at("2026-12-24")
    # Christmas and the weekend name the session before them, whose key was used already.
    for day in ("2026-12-25", "2026-12-26", "2026-12-27"):
        assert [job.key for job in real.plan(at(day))] == ["leads:2026-12-24"]
    # Once the next session is open it is too late, and that session has not closed yet.
    assert real.plan(at("2026-12-28", "09:14"))
    assert real.plan(at("2026-12-28", "09:15")) == []
    assert [job.key for job in real.plan(at("2026-12-28", "15:30"))] == ["leads:2026-12-28"]


def test_a_sample_list_does_not_wait_for_a_file() -> None:
    (job,) = DailyLeads(cast("Any", None), PROVIDER, AnnouncementStore()).plan(EVENING)
    # Its own key: real prices that are turned on in the same evening still get their list.
    assert job.key == "leads:sample:2026-12-18"
    assert job.run_after == at("2026-12-18", "15:30")


async def test_the_job_scans_every_stock_and_a_repeat_adds_nothing(client: Client) -> None:
    rule = Rule()
    job = leads_job(client, rule=rule).functions()[KIND]
    assert await run(job) == {"status": "saved", "leads": 1}
    assert rule.stocks == [found.symbol for found in PROVIDER.instruments()]
    assert rule.last == DAY

    assert await run(job) == {"status": "there already"}
    shown = (await client.get("/api/v1/leads")).json()
    assert (shown["day"], shown["synthetic"], len(shown["leads"])) == ("2026-12-18", True, 1)
    assert shown["issues"] == []


async def test_a_day_without_a_lead_is_saved_too(client: Client) -> None:
    job = leads_job(client, rule=lambda *_: Picks()).functions()[KIND]
    assert await run(job) == {"status": "saved", "leads": 0}
    assert await saved_days(client) == [DAY]


class NoFiles(SyntheticProvider):
    def last_session(self) -> date:
        raise ToolError("No NSE prices are loaded yet.")


class Hole(SyntheticProvider):
    """Says it has a later session, but not this one."""

    def panel(
        self, symbols: list[str], start: date | None = None, end: date | None = None
    ) -> Panel:
        assert end is not None
        return super().panel(symbols, start, end - timedelta(days=1))


@pytest.mark.parametrize(
    "provider", [SyntheticProvider(end=date(2026, 12, 17)), NoFiles(end=DAY), Hole(end=DAY)]
)
async def test_old_prices_are_never_saved_as_todays_leads(
    client: Client, provider: SyntheticProvider
) -> None:
    with pytest.raises(NotYet, match="not there yet") as waits:
        await run(leads_job(client, provider=provider).functions()[KIND])
    assert waits.value.wait == timedelta(minutes=15)
    with pytest.raises(Failed, match="has opened"):  # which raises the alert JobsFailing
        await run(leads_job(client, NEXT_OPEN, provider=provider).functions()[KIND])
    assert await saved_days(client) == []


async def test_nothing_is_saved_once_the_next_session_is_open(client: Client) -> None:
    with pytest.raises(Failed, match="has opened"):
        await run(leads_job(client, NEXT_OPEN).functions()[KIND])
    # Also when it opens while the rules are at work.
    now = [NEXT_OPEN - timedelta(seconds=1)]

    def slow(*given: Any) -> Picks:
        now[0] = NEXT_OPEN
        return Rule()(*given)

    with pytest.raises(Failed, match="has opened"):
        await run(leads_job(client, lambda: now[0], slow).functions()[KIND])
    assert await saved_days(client) == []


def nse_says(*subjects: str, symbol: str = "ZELQORA") -> Callable[[str], bytes]:
    rows = [{"symbol": symbol, "category": "Updates", "subject": text} for text in subjects]
    return lambda _: json.dumps(rows).encode()


async def test_made_up_announcements_never_explain_real_prices(client: Client) -> None:
    rule = Rule()
    await run(leads_job(client, rule=rule).functions()[KIND])
    assert rule.announced  # sample prices get the sample ones

    await run(leads_job(client, rule=rule, provider=REAL).functions()[KIND])
    assert rule.announced == []
    saved = await client.services.leads.read(False)
    assert saved is not None
    assert saved.list.issues == ("The company announcements of 2026-12-18 were not loaded.",)


async def test_the_list_waits_a_while_for_the_announcements(client: Client) -> None:
    rule = Rule()
    with pytest.raises(NotYet, match="announcements"):
        await run(leads_job(client, rule=rule, provider=REAL, wait=True).functions()[KIND])

    load_announcements(DAY, fetch=nse_says("Wins an order"))
    load_announcements(date(2026, 12, 19), fetch=nse_says("Said a day later"))
    now = at("2026-12-19", "20:00")
    await run(leads_job(client, now, rule, REAL, wait=True).functions()[KIND])
    assert [item.subject for item in rule.announced] == ["Wins an order"]
    saved = await client.services.leads.read(False)
    assert saved is not None
    assert saved.list.issues == ()


async def test_the_list_goes_on_without_them_at_nine(client: Client) -> None:
    job = leads_job(client, at("2026-12-18", "21:00"), provider=REAL, wait=True).functions()[KIND]
    assert await run(job) == {"status": "saved", "leads": 1}


async def test_with_no_settings_the_worker_makes_the_sample_list(client: Client) -> None:
    services = client.services
    functions, plans = all_jobs(services, JobQueue(services.sessions))
    assert KIND in functions
    assert announcement_jobs.KIND not in functions
    keys = [job.key for plan in plans[1:] for job in _planned(plan, EVENING)]
    assert "leads:sample:2026-12-18" in keys


def _planned(plan: Any, now: datetime) -> list[Any]:
    found = plan(now)
    if isinstance(found, Awaitable):
        cast("Any", found).close()
        return []
    return list(found)


async def test_one_day_by_hand(connect: Connect) -> None:
    async with connect() as client:
        given = Overrides(provider=PROVIDER, clock=lambda: EVENING, warm_up=False)
        save = partial(by_hand.save, client.services.settings, overrides=given)
        assert (await save(DAY)).startswith("The list of 2026-12-18 is saved, with ")
        assert "saved before" in await save(DAY)
        with pytest.raises(Failed, match="not a trading day"):
            await save(date(2026, 12, 25))
        with pytest.raises(Failed, match="has opened"):
            await save(date(2026, 12, 17))
        assert await saved_days(client) == [DAY]


# The announcements.

MONDAY = date(2026, 12, 21)


def announcements_job(client: Client, now: datetime, fetch: Callable[[str], bytes]) -> JobFunction:
    days = PriceDays(client.services.sessions, ANNOUNCEMENTS)
    load = partial(load_announcements, fetch=fetch)
    return AnnouncementDays(days, load=load, clock=lambda: now).functions()[announcement_jobs.KIND]


def test_the_announcements_have_one_job_for_each_session() -> None:
    assert [job.key for job in announcement_jobs.plan(at("2026-12-27"))] == [
        f"announcements:2026-12-{day}" for day in (21, 22, 23, 24)
    ]


async def test_announcements_since_the_last_session_are_loaded_once(client: Client) -> None:
    asked: list[str] = []

    def fetch(url: str) -> bytes:
        asked.append(url.rpartition("=")[2])
        return nse_says("Board meets", "Board meets", "Wins an order")(url)

    job = announcements_job(client, at("2026-12-21"), fetch)
    assert await run(job, MONDAY) == {"status": "ok", "rows": 12}
    # Friday again, for what was said late in the evening, and the weekend.
    assert asked == ["18-12-2026", "19-12-2026", "20-12-2026", "21-12-2026"]
    store = AnnouncementStore(clock=lambda: datetime(2026, 12, 24, tzinfo=UTC))
    first = store.read("ZELQORA").items
    await run(job, MONDAY)
    assert store.read("ZELQORA").items == first
    assert len(first) == 12

    (status,) = await daily_status(client.services.sessions, [ANNOUNCEMENTS], at("2026-12-22"))
    assert (status["last_complete_session"], status["rows"]) == (MONDAY, 3)
    assert (status["late"], status["gaps"], status["synthetic"]) == (False, [], False)


async def test_a_failed_download_is_retried_and_then_visible(client: Client) -> None:
    def refused(_: str) -> bytes:
        raise RuntimeError("403")

    with pytest.raises(NotYet, match="403") as waits:
        await run(announcements_job(client, at("2026-12-21"), refused), MONDAY)
    assert waits.value.wait == timedelta(minutes=15)
    for answer in (refused, lambda _: b"[]", lambda _: b"<html>Not found</html>"):
        with pytest.raises(Failed):
            await run(announcements_job(client, at("2026-12-22"), answer), MONDAY)
    (status,) = await daily_status(
        client.services.sessions, [ANNOUNCEMENTS], at("2026-12-22", "08:00")
    )
    assert (status["late"], status["gap_count"]) == (True, 1)
    assert status["gaps"][0]["day"] == MONDAY
    assert status["gaps"][0]["status"] == "failed"


async def test_the_announcements_are_off_until_a_setting_turns_them_on(connect: Connect) -> None:
    assert Settings().announcements_sync is False
    async with connect(announcements_sync=True) as client:
        functions, plans = all_jobs(client.services, JobQueue(client.services.sessions))
        assert announcement_jobs.KIND in functions
        assert announcement_jobs.plan in plans
