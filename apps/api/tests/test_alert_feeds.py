"""Alerts on the paper account, the news and the forecasts, from what the app has stored."""

from __future__ import annotations

from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, time, timedelta
from typing import Any

import pytest
from api_support import LAST_SESSION, PROVIDER, Client, Connect, FakeWorldMonitor, until
from harness.calendar import IST
from harness_api import alert_feeds
from harness_api.context import Caller, acting_as
from harness_api.db import PaperAccountRow
from harness_api.paper import PaperService
from harness_api.tenancy import current_organisation
from harness_api.worldmonitor.normalise import Event
from sqlalchemy import select
from test_forecast_views import STOCK, model, move, save, say
from test_organisations import BETA, ORDERS, two

NEXT_SESSION = move(LAST_SESSION, 1)
LOSS = {"name": "Loss", "trigger": {"kind": "daily_loss"}, "repeat": "every"}


@pytest.fixture(autouse=True)
def rounds(monkeypatch: pytest.MonkeyPatch) -> Counter[str]:
    """How many rounds each organisation's alerts looked at each source."""
    monkeypatch.setattr(alert_feeds, "_LOOK_SECONDS", 0.02)
    done: Counter[str] = Counter()
    real = alert_feeds._try

    async def counted(look: Any) -> None:
        await real(look)
        done[f"{current_organisation()} {look.__name__}"] += 1

    monkeypatch.setattr(alert_feeds, "_try", counted)
    return done


async def some_rounds(rounds: Counter[str], name: str, organisation: str = "default") -> None:
    """Long enough for a second alert to come, if there were one."""
    enough = rounds[f"{organisation} {name}"] + 3

    async def passed() -> bool:
        return rounds[f"{organisation} {name}"] >= enough

    await until(passed)


async def call(client: Client, tool: str, /, **arguments: Any) -> dict[str, Any]:
    reply = await client.post(f"/api/v1/tools/{tool}", json={"arguments": arguments})
    assert reply.status_code == 200, reply.text
    return dict(reply.json()["data"])


async def inbox(client: Client) -> list[dict[str, Any]]:
    return list((await call(client, "list_notifications"))["notifications"])


async def first_message(client: Client) -> dict[str, Any]:
    async def came() -> bool:
        return bool(await inbox(client))

    await until(came)
    (found,) = await inbox(client)
    return found


# --- the paper account


@pytest.fixture
def after_the_close(monkeypatch: pytest.MonkeyPatch) -> None:
    """The alerts' clock, on the evening of the session that ``next_session`` brings."""

    class Evening:
        def now(self) -> datetime:
            return datetime.combine(NEXT_SESSION, time(18), IST).astimezone(UTC)

    monkeypatch.setattr("harness_monitoring.service.SystemClock", Evening)


async def accounts(client: Client, organisation: str) -> list[str]:
    with acting_as(Caller(organisation_id=organisation)):
        async with client.services.sessions() as session:
            return list(await session.scalars(select(PaperAccountRow.id)))


async def lose(client: Client) -> None:
    """Buy, so that the charges are a loss in the next session, and then make the limit small."""
    order = {"symbol": "ZELQORA", "side": "BUY", "quantity": 10}
    assert (await client.post(ORDERS, json=order)).json()["status"] != "REJECTED"
    if PROVIDER.last_session() == LAST_SESSION:
        PROVIDER.next_session()
    account = (await client.get("/api/v1/paper/account")).json()
    limits = account["limits"] | {"max_daily_loss": "1.00"}
    change = {"limits": limits, "reason": "A small limit"}
    assert (await client.post("/api/v1/paper/limits", json=change)).status_code == 200


@pytest.mark.usefixtures("after_the_close")
async def test_a_loss_alerts_only_the_organisation_that_lost(
    connect: Connect, rounds: Counter[str]
) -> None:
    async with two(connect) as (first, other):
        for one in (first, other):
            await call(one, "create_alert", **LOSS)
        await some_rounds(rounds, "account", BETA)
        assert await accounts(first, BETA) == [], "a look opens no account"
        order = {"symbol": "ZELQORA", "side": "BUY", "quantity": 10}
        assert (await other.post(ORDERS, json=order)).json()["status"] != "REJECTED"

        await lose(first)
        found = await first_message(first)
        assert found["title"].startswith("[SAMPLE] Today's loss is ₹")
        assert found["title"].endswith("of the ₹1.00 daily limit")
        await some_rounds(rounds, "account")
        await some_rounds(rounds, "account", BETA)
        assert len(await inbox(first)) == 1
        assert await inbox(other) == [], "it lost as much, far below its own limit"


@pytest.mark.usefixtures("after_the_close")
async def test_a_loss_alerts_once_a_day_also_after_a_restart(
    connect: Connect, rounds: Counter[str]
) -> None:
    async with connect() as client:
        await call(client, "create_alert", **LOSS)
        await lose(client)
        found = await first_message(client)
    async with connect() as client:
        await some_rounds(rounds, "account")
        assert [m["id"] for m in await inbox(client)] == [found["id"]]


@pytest.mark.usefixtures("after_the_close")
async def test_a_look_at_the_account_saves_nothing(client: Client) -> None:
    order = {"symbol": "ZELQORA", "side": "BUY", "quantity": 10}
    await client.post(ORDERS, json=order)
    PROVIDER.next_session()
    paper: PaperService = client.services.paper
    before = paper.saved
    risk = await paper.peek()
    assert risk is not None
    assert risk.as_of == NEXT_SESSION
    assert paper.saved == before, "the fill is in the look, not in the books"
    assert risk == await paper.risk()


@pytest.mark.usefixtures("after_the_close")
async def test_the_first_look_after_a_restart_saves_nothing(connect: Connect) -> None:
    """The first use of another organisation's account also compares its books."""
    order = {"symbol": "ZELQORA", "side": "BUY", "quantity": 10}
    async with two(connect) as (first, other):
        assert (await other.post(ORDERS, json=order)).json()["status"] != "REJECTED"
        PROVIDER.next_session()
        services = first.services
        rows = select(PaperAccountRow.id, PaperAccountRow.version, PaperAccountRow.updated_at)
        with acting_as(Caller(organisation_id=BETA)):
            async with services.sessions() as session:
                before = (await session.execute(rows)).all()
            restarted = PaperService(
                services.sessions, PROVIDER, services.audit, organisation=BETA, check_on_use=True
            )
            risk = await restarted.peek()
            async with services.sessions() as session:
                after = (await session.execute(rows)).all()
        assert risk is not None
        assert risk.as_of == NEXT_SESSION
        assert len(before) == 1
        assert after == before


# --- news


def story(number: int, title: str, **fields: Any) -> Event:
    values: dict[str, Any] = {
        "id": f"n{number}",
        "title": title,
        "category": "economic",
        "severity": "high",
        "country": "IN",
        "source": "Test Wire",
        "url": None,
        "occurred_at": None,
        **fields,
    }
    return Event(**values)


@asynccontextmanager
async def with_news(connect: Connect, ticks: int) -> AsyncIterator[Client]:
    async with connect(
        worldmonitor=FakeWorldMonitor(), live_sample_ticks_per_second=ticks
    ) as client:
        yield client


@pytest.mark.parametrize("ticks", [0, 1], ids=["real clock", "sample clock"])
async def test_a_story_raises_one_alert_also_after_a_restart(
    connect: Connect, rounds: Counter[str], monkeypatch: pytest.MonkeyPatch, ticks: int
) -> None:
    monkeypatch.setattr(
        "harness_api.market.feed.practice_clock",
        lambda: lambda: datetime.now(IST) - timedelta(days=3),
    )
    news = {"kind": "event", "keywords": ["merger"], "kinds": ["economic"], "tags": ["IN"]}
    async with with_news(connect, ticks) as client:
        await client.services.world_events.save([story(1, "An old merger")])
        await call(client, "create_alert", name="M&A", trigger=news, repeat="every")
        linked = news | {"keywords": [], "min_severity": 0.9}
        stock = {"instrument_id": f"NSE:{STOCK}", "repeat": "every"}
        await call(client, "create_alert", name="Mine", trigger=linked, **stock)
        await client.services.world_events.save(
            [
                story(2, "A merger is agreed"),
                story(3, "Emergers of all kinds"),
                story(4, "A merger abroad", country="US"),
            ]
        )
        found = await first_message(client)
        assert found["title"] == "[SAMPLE] News: A merger is agreed"
        await some_rounds(rounds, "news")
        assert len(await inbox(client)) == 1

        name = next(i.name for i in PROVIDER.instruments() if i.symbol == STOCK)
        await client.services.world_events.save(
            [
                story(5, f"{name.removesuffix(' (demo)')} wins an order"),
                story(6, f"{name.removesuffix(' (demo)')} opens an office", severity="low"),
            ]
        )

        async def second() -> bool:
            return len(await inbox(client)) == 2

        await until(second)
        assert (await inbox(client))[0]["instrument_id"] == f"NSE:{STOCK}"
        ids = [m["id"] for m in await inbox(client)]

    async with with_news(connect, ticks) as client:  # a restart reads the same stories again
        await some_rounds(rounds, "news")
        assert [m["id"] for m in await inbox(client)] == ids


async def test_an_alert_on_confirmed_news_is_refused(connect: Connect) -> None:
    trigger = {"kind": "event", "keywords": ["merger"], "verified_only": True}
    async with with_news(connect, 0) as client:
        arguments = {"name": "x", "trigger": trigger}
        reply = await client.post("/api/v1/tools/create_alert", json={"arguments": arguments})
        assert reply.status_code == 400
        assert "confirmed news" in reply.json()["error"]["message"]


# --- forecasts


async def test_a_changed_forecast_raises_one_alert(connect: Connect, rounds: Counter[str]) -> None:
    before = move(LAST_SESSION, -1)
    other = PROVIDER.instruments()[1].symbol
    async with connect() as client:
        await model(client, "m1", "active")
        await model(client, "m2", "shadow")
        for name in ("m1", "m2"):
            await save(client, say(STOCK, before, 0.5, name), say(other, before, 0.5, name))
        for symbol in (STOCK, other):
            await call(
                client,
                "create_alert",
                name="Model",
                instrument_id=f"NSE:{symbol}",
                trigger={"kind": "forecast_change", "points": 10},
                repeat="every",
            )
        now = datetime.now(UTC)
        # Only the forecast that the app shows counts, and that is the active model's.
        await save(client, say(STOCK, LAST_SESSION, 0.2, "m2", created_at=now))
        await save(
            client,
            say(STOCK, LAST_SESSION, 0.62, created_at=now),
            say(other, LAST_SESSION, 0.55, created_at=now),
        )
        found = await first_message(client)
        assert found["title"] == (
            f"[SAMPLE] {STOCK} forecast changed: chance of a rise 50.0% before, 62.0% now"
        )
        await some_rounds(rounds, "forecasts")
        assert len(await inbox(client)) == 1

    async with connect() as client:  # a restart
        await some_rounds(rounds, "forecasts")
        assert [m["id"] for m in await inbox(client)] == [found["id"]]
