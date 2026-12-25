"""A saved forecast is watched on live prices, and a broken one becomes a message in the app."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from typing import Any, cast

from api_support import Client, Connect, until
from harness.calendar import IST
from harness.market import SyntheticProvider
from harness_api.alerts import AlertsByOrganisation
from harness_api.forecast_watch import ForecastWatch
from harness_market.providers import practice_clock
from harness_prediction import DataKind, NoForecast
from test_forecast_views import CALENDAR, STOCK, SYMBOLS, get, model, move, save, say

# The session before the one that the sample prices of this moment belong to.
DAY = CALENDAR.previous_session(practice_clock()().astimezone(IST).date())
PRICES = SyntheticProvider()


def close(symbol: str) -> float:
    return float(PRICES.panel([symbol])["close"][symbol].iloc[-1])


async def messages(client: Client) -> list[dict[str, Any]]:
    reply = await client.post("/api/v1/tools/list_notifications", json={"arguments": {}})
    assert reply.status_code == 200, reply.text
    found: list[dict[str, Any]] = reply.json()["data"]["notifications"]
    return found


async def look(client: Client) -> None:
    """A round of the process whose turn it is. Right after a start it has to take it first."""
    services = client.services
    every = services.alerts_by_organisation
    assert every is not None

    async def ready() -> bool:
        return len(every.checked_here()) == len(every.services())

    await until(ready)
    await ForecastWatch(services.sessions, every, synthetic=True).look()


async def test_a_price_against_the_forecast_becomes_one_message(connect: Connect) -> None:
    async with connect(live_sample_ticks_per_second=2000) as client:
        await model(client, stage="shadow")
        # The price is now about 5% below where the first starts, and 3% proves it wrong.
        broken = say(STOCK, DAY, 0.62, reference_close=close(STOCK) * 1.05)
        fine = say(SYMBOLS[1], DAY, 0.62, reference_close=close(SYMBOLS[1]) * 0.95)
        await save(client, broken, fine)
        await look(client)

        async def came() -> bool:
            return bool(await messages(client))

        await until(came, 30)
        (found,) = await messages(client)
        assert STOCK in found["title"] and "no longer holds" in found["title"]
        assert found["is_sample"] is True
        assert found["body"].startswith("A bullish forecast over 5 sessions. The price ")
        assert "limit 3%" in found["body"]

        await look(client)  # a repeat, as after a restart, adds nothing
        service = client.services.alerts
        assert service is not None
        assert len(service.service.forecasts.list()) == 2
        assert len(await messages(client)) == 1

        (shown,) = (await get(client, f"/stocks/{STOCK}"))["forecasts"]
        assert shown["watched"] is True
        assert shown["breaks_at"] == broken.reference_close * 0.97


async def test_only_fair_forecasts_of_these_prices_are_watched(client: Client) -> None:
    await model(client, stage="shadow")
    await model(client, "real", is_sample=False)
    await save(client, say(SYMBOLS[0], DAY, 0.6), late=True)
    await save(client, say(SYMBOLS[1], DAY, 0.6), reason="direction_unclear")
    await save(client, say(SYMBOLS[2], DAY, 0.6, "real", data_kind=DataKind.REAL))
    none = say(SYMBOLS[3], DAY, 0.5).model_dump(include=set(NoForecast.model_fields))
    await save(client, NoForecast(**none, reason="no trade"))
    over = move(DAY, -9)  # its last day has passed
    await save(client, say(SYMBOLS[4], over, 0.6))
    await look(client)
    service = client.services.alerts
    assert service is not None
    assert service.service.forecasts.list() == ()
    (late,) = (await get(client, f"/stocks/{SYMBOLS[0]}"))["forecasts"]
    assert late["watched"] is False


async def test_one_broken_alerts_file_does_not_cost_the_others(client: Client) -> None:
    await model(client, stage="shadow")
    await save(client, say(STOCK, DAY, 0.6))
    alerts = client.services.alerts
    assert alerts is not None
    both = [("broken", object()), ("fine", alerts)]
    fake = cast(AlertsByOrganisation, SimpleNamespace(checked_here=lambda: both))
    await ForecastWatch(client.services.sessions, fake, synthetic=True).look()
    assert len(alerts.service.forecasts.list()) == 1


async def changes(client: Client) -> list[str]:
    return [m["title"] for m in await messages(client) if "chance of a gain" in m["title"]]


async def test_a_turned_forecast_is_told_once_also_after_a_restart(client: Client) -> None:
    await model(client, stage="shadow")
    await model(client, "m2", stage="shadow")
    turned, other_model = STOCK, SYMBOLS[1]
    before = move(DAY, -1)
    await save(client, say(turned, before, 0.62), say(other_model, before, 0.62))
    for symbol in (turned, other_model):
        alert = {
            "name": symbol,
            "instrument_id": f"NSE:{symbol}",
            "trigger": {"kind": "forecast_change"},
            "repeat": "every",
        }
        made = await client.post("/api/v1/tools/create_alert", json={"arguments": alert})
        assert made.status_code == 200, made.text
    await look(client)
    assert await changes(client) == []

    # One that a limit left out still shows in the app, so its turn counts.
    await save(client, say(turned, DAY, 0.4), reason="direction_unclear")
    await save(client, say(other_model, DAY, 0.4, "m2"))
    await look(client)  # a new watch each time, as after a restart
    await look(client)
    (title,) = await changes(client)
    assert title == (
        f"[SAMPLE] {turned} forecast turned down: chance of a gain 62.0% before, 40.0% now"
    )


async def test_a_process_that_waits_for_its_turn_leaves_the_change_to_the_other(
    connect: Connect,
) -> None:
    async with connect() as checking:
        await model(checking, stage="shadow")
        await save(checking, say(STOCK, move(DAY, -1), 0.62))
        trigger = {"kind": "forecast_change"}
        alert = {"name": "x", "instrument_id": f"NSE:{STOCK}", "trigger": trigger}
        made = await checking.post("/api/v1/tools/create_alert", json={"arguments": alert})
        assert made.status_code == 200, made.text
        await look(checking)
        async with connect() as waiting:
            await save(checking, say(STOCK, DAY, 0.4))
            every = waiting.services.alerts_by_organisation
            assert every is not None and every.checked_here() == []
            await ForecastWatch(waiting.services.sessions, every, synthetic=True).look()
            assert await changes(checking) == []
        await look(checking)
        assert len(await changes(checking)) == 1


def test_the_day_is_one_that_the_clock_has_passed() -> None:
    assert datetime.now(IST).date() > DAY
