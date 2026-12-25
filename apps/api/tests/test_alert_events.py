"""New announcements, news, forecasts and the day's loss become alerts, once and for their owner."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import pandas as pd
from api_support import LAST_SESSION, PROVIDER, Client, Connect, until
from harness.calendar import IST, SessionCalendar
from harness.paper import DayResult
from harness_api.alert_events import AlertEvents
from harness_api.context import Caller, acting_as
from harness_api.services import Overrides
from harness_api.settings import Settings
from harness_api.world_events import EventStore
from harness_api.worldmonitor.normalise import Event
from harness_market import AnnouncementStore
from harness_market.session import EXTRA_HOLIDAYS
from oq_data.announcements import write_announcements
from oq_data.config import get_paths
from test_forecast_views import SYMBOLS, model, move, save, say
from test_organisations import BETA, two
from test_sample_events import app_with

STOCK = "ZELQORA"
FILED = {"kind": "event", "kinds": ["announcement"]}
NEWS = {"kind": "event", "kinds": ["news"]}


def file(subject: str, symbol: str = STOCK, day: date | None = None) -> None:
    """What the job that loads announcements does."""
    row = {
        "date": (day or datetime.now(IST).date()).isoformat(),
        "symbol": symbol,
        "category": "Board Meeting",
        "subject": subject,
        "attachment": "-",
    }
    write_announcements(pd.DataFrame([row]), paths=get_paths())


async def alert(client: Client, trigger: Mapping[str, Any], stock: str | None = STOCK) -> str:
    spec = {"name": "x", "trigger": trigger, "repeat": "every"}
    spec["instrument_id"] = stock and f"NSE:{stock}"
    reply = await client.post("/api/v1/tools/create_alert", json={"arguments": spec})
    assert reply.status_code == 200, reply.text
    return str(reply.json()["data"]["alert"]["id"])


async def messages(client: Client) -> list[dict[str, Any]]:
    reply = await client.post("/api/v1/tools/list_notifications", json={"arguments": {}})
    assert reply.status_code == 200, reply.text
    found: list[dict[str, Any]] = reply.json()["data"]["notifications"]
    return found


def watch(client: Client, **changes: Any) -> AlertEvents:
    app = client.services
    assert app.alerts_by_organisation is not None
    given = {
        # The app of these tests lives on its newest session. The files are written now.
        "announcements": AnnouncementStore(samples=app.provider.synthetic),
        "papers": app.papers,
        "forecasts": app.forecasts,
        "synthetic": app.provider.synthetic,
        **changes,
    }
    return AlertEvents(app.alerts_by_organisation, app.sessions, **given)


async def came(client: Client, count: int) -> list[dict[str, Any]]:
    async def there() -> bool:
        return len(await messages(client)) >= count

    await until(there, 20)
    found = await messages(client)
    assert len(found) == count
    return found


async def test_a_new_announcement_is_one_message_also_after_a_restart(connect: Connect) -> None:
    file("Old news")
    async with connect() as client:
        await watch(client).look()
        await alert(client, FILED)
        await watch(client).look()
        file("Wins a contract")
        file("Another company's", "VAULTORA")
        for _ in range(2):
            await watch(client).look()
        (found,) = await came(client, 1)
        assert found["title"] == f"Announcement: {STOCK}: Board Meeting: Wins a contract"
        assert (found["instrument_id"], found["is_sample"]) == (f"NSE:{STOCK}", False)
    async with connect() as client:
        await watch(client).look()
        file("Pays a dividend")
        await watch(client).look()
        newest, _ = await came(client, 2)
        assert "Pays a dividend" in newest["title"]


async def test_an_alert_hears_only_of_what_came_after_it(connect: Connect) -> None:
    async with connect() as client:
        await watch(client).look()
        file("Came before the alert")
        await alert(client, FILED)
        await watch(client).look()
        file("Came after it")
        await watch(client).look()
        (found,) = await came(client, 1)
        assert "Came after it" in found["title"]


async def test_a_made_up_announcement_is_marked(connect: Connect) -> None:
    async with connect() as client:
        now = [datetime.now(UTC)]
        store = AnnouncementStore(clock=lambda: now[0])
        changes = {"announcements": store, "clock": lambda: now[0]}
        await watch(client, **changes).look()
        await alert(client, FILED)
        tomorrow = now[0].astimezone(IST).date() + timedelta(days=1)
        now[0] = datetime.combine(tomorrow, time(), IST)  # the samples move on with the days
        await watch(client, **changes).look()
        found = await came(client, 1)
        assert all(m["is_sample"] for m in found)
        assert all(m["title"].startswith("[SAMPLE] ") for m in found)


def story(number: int, title: str, age: timedelta = timedelta()) -> Event:
    return Event(
        id=f"e{number}",
        title=title,
        category="news",
        severity="high",
        country="IN",
        source="Wire",
        url=None,
        occurred_at=(datetime.now(UTC) - age).isoformat(),
    )


async def test_stored_news_reaches_the_alert_of_a_stock_it_bears_on(connect: Connect) -> None:
    async with connect() as client:
        store = EventStore(client.services.sessions, PROVIDER)
        await store.save([story(1, "Zelqora Systems opens a plant")])
        await watch(client).look()
        await alert(client, NEWS)
        await store.save(
            [
                story(2, "Zelqora Systems wins an order"),
                story(3, "Vaultora Bank opens a branch"),
                story(4, "Zelqora Systems, an old story", timedelta(days=2)),
            ]
        )
        for _ in range(2):
            await watch(client).look()
        (found,) = await came(client, 1)
        assert found["title"] == "News: Zelqora Systems wins an order"
        assert "Not confirmed yet" in found["body"] and "\nWhy: " in found["body"]
        assert found["is_sample"] is False


async def test_a_loss_past_the_limit_is_one_message(connect: Connect) -> None:
    lost = [0]

    class Papers:
        def ours(self) -> Any:
            return self

        async def day_result(self) -> DayResult:
            return DayResult(last_session(), Decimal(lost[0]), Decimal(30_000))

    async with connect() as client:
        await alert(client, {"kind": "daily_loss", "pct_of_limit": 80}, None)
        await alert(client, FILED)
        for lost[0] in (23_000, 24_000, 26_000):
            await watch(client, papers=Papers()).look()
        (found,) = await came(client, 1)
        assert "loss" in found["title"] and "80% of the" in found["title"]
        assert found["is_sample"] is True, "the account trades on sample prices"


def last_session() -> date:
    """The one whose loss still counts now: that of today, or the last one before today."""
    calendar, today = SessionCalendar(EXTRA_HOLIDAYS), datetime.now(IST).date()
    return today if calendar.is_session(today) else calendar.previous_session(today)


async def test_the_account_says_what_it_lost_in_its_session(connect: Connect) -> None:
    async with connect() as client:
        order = {"symbol": STOCK, "side": "BUY", "quantity": 1, "order_type": "MARKET"}
        reply = await client.post("/api/v1/paper/orders", json=order)
        assert reply.is_success, reply.text
        account = await client.next_session()
        result = await client.services.papers.ours().day_result()
        assert result.session.isoformat() == account["as_of"]
        assert result.loss == Decimal(account["starting_cash"]) - Decimal(account["equity"]) > 0
        assert result.limit == Decimal(account["limits"]["max_daily_loss"])


async def test_a_changed_forecast_is_one_message_also_after_a_restart(connect: Connect) -> None:
    before, other = move(LAST_SESSION, -1), SYMBOLS[1]
    async with connect() as client:
        await model(client, "m1", "active")
        await model(client, "m2", "shadow")
        for name in ("m1", "m2"):
            await save(client, say(STOCK, before, 0.5, name), say(other, before, 0.5, name))
        await save(client, say(other, LAST_SESSION, 0.9, created_at=datetime.now(UTC)))
        for stock in (STOCK, other):
            await alert(client, {"kind": "forecast_change", "points": 10}, stock)
        now = {"created_at": datetime.now(UTC)}
        # Only the forecast that the app shows counts, and that is the active model's.
        await save(client, say(STOCK, LAST_SESSION, 0.2, "m2", **now))
        await watch(client).look()
        assert await messages(client) == [], "another model's, and one from before the alert"
        await save(client, say(STOCK, LAST_SESSION, 0.62, **now))
        for _ in range(2):
            await watch(client).look()
        (found,) = await came(client, 1)
        assert found["title"] == (
            f"[SAMPLE] {STOCK} forecast changed: chance of a rise 50.0% before, 62.0% now"
        )
        assert found["instrument_id"] == f"NSE:{STOCK}"
    async with connect() as client:
        await watch(client).look()
        assert [m["id"] for m in await messages(client)] == [found["id"]]


async def test_an_organisation_hears_of_its_own_alerts_only(connect: Connect) -> None:
    async with two(connect) as (first, other):
        with acting_as(Caller(organisation_id=BETA)):
            assert first.services.alerts_by_organisation is not None
            await first.services.alerts_by_organisation.ours()
        await watch(first).look()
        await alert(first, FILED)
        file("Wins a contract")
        await watch(first).look()
        await came(first, 1)
        assert await messages(other) == []
        await alert(other, FILED)
        await watch(first).look()
        assert await messages(other) == [], "it was there before their alert"
        file("Pays a dividend")
        await watch(first).look()
        await came(first, 2)
        await came(other, 1)


async def test_with_real_prices_nothing_is_made_up(database_url: str) -> None:
    settings = Settings(
        database_url=database_url,  # type: ignore[arg-type]  # Pydantic makes it a secret
        market_provider="bhavcopy",
        live_sample_ticks_per_second=0,
    )
    async with app_with(settings, Overrides(warm_up=False)) as client:
        for path in ("/market/announcements", f"/market/announcements/{STOCK}"):
            body = (await client.get(f"/api/v1{path}")).json()
            assert body["announcements"] == []
            meta = body["meta"]
            assert (meta["synthetic"], meta["loaded"]) == (False, False)
            assert meta["issues"] == ["No company announcements are loaded yet."]
        feed = await client.services.research.service.news.latest()
        assert feed.items == [] and feed.synthetic is False and "not loaded" in (feed.note or "")
        await alert(client, FILED)
        await alert(client, {"kind": "daily_loss"}, None)
        await watch(client).look()  # no prices and no news: nothing to say, and no error
        assert await messages(client) == []
        file("Wins a contract")
        body = (await client.get("/api/v1/market/announcements")).json()
        assert len(body["announcements"]) == 1 and body["meta"]["loaded"] is True
        await watch(client).look()
        (found,) = await came(client, 1)
        assert found["is_sample"] is False
