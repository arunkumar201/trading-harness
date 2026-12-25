"""The owner's optional Yahoo backup for a listed share with no stored price. No network."""

from __future__ import annotations

import time
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from api_support import Client
from harness_api.context import Caller, Role
from harness_api.listings import yahoo
from harness_api.services import Services
from harness_market import InstrumentId, TimeBar
from harness_market.session import IST, OPEN
from test_listings_open import app_with, error_of, listed, stored

URL = "/api/v1/integrations/yahoo_prices"
CHART = "market/bars/{}?backup=true"


class FakeYahoo:
    def __init__(self, fail: Exception | None = None, seconds: float = 0) -> None:
        self.asked: list[str] = []
        self.fail, self.seconds = fail, seconds

    def daily(self, instruments: Sequence[InstrumentId], start: date, end: date) -> list[TimeBar]:
        self.asked += [i.suffixed() for i in instruments]
        time.sleep(self.seconds)
        if self.fail:
            raise self.fail
        value = Decimal(100)
        at = datetime.combine(date(2026, 12, 18), OPEN, IST)
        return [TimeBar(i, "1d", at, value, value, value, value, 1, "fake") for i in instruments]


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeYahoo:
    found = FakeYahoo()
    monkeypatch.setattr(yahoo, "source", lambda: found)
    return found


async def turn_on(client: Client) -> None:
    body = {"revision": 0, "enabled": True, "settings": {"terms_checked": True}}
    reply = await client.patch(URL, json=body)
    assert reply.status_code == 200, reply.text


def rows() -> tuple[object, ...]:
    return "TCS", "INFY", listed("BSE:RELIANCE", "500325"), listed("BSE:500999", "500999")


async def test_off_until_the_owner_turns_it_on(
    database_url: str, tmp_path: Path, fake: FakeYahoo
) -> None:
    prices = stored(tmp_path / "bars", date(2026, 12, 18))
    async with app_with(database_url, prices, *rows()) as client:
        assert await error_of(client, CHART.format("TCS")) == (404, "no_prices")
        assert fake.asked == []


async def test_one_share_a_request_labelled_and_never_counted_as_a_price(
    database_url: str, tmp_path: Path, fake: FakeYahoo
) -> None:
    prices = stored(tmp_path / "bars", date(2026, 12, 18))
    async with app_with(database_url, prices, *rows()) as client:
        await turn_on(client)
        # Without the chart's flag, as the watchlist asks, Yahoo hears nothing.
        assert await error_of(client, "market/bars/TCS") == (404, "no_prices")
        assert fake.asked == []

        reply = await client.get(f"/api/v1/{CHART.format('TCS')}")
        assert reply.status_code == 200, reply.text
        assert reply.json()["label"] == "Yahoo Finance, unofficial, may be delayed, 18 Dec 2026"
        assert fake.asked == ["TCS.NS"]
        await client.get(f"/api/v1/{CHART.format('TCS')}")
        assert fake.asked == ["TCS.NS"], "kept for 15 minutes"

        # BSE by ticker, never by scrip code, and nothing for a share known only by its code.
        assert (await client.get(f"/api/v1/{CHART.format('BSE:RELIANCE')}")).status_code == 200
        assert fake.asked == ["TCS.NS", "RELIANCE.BO"]
        assert await error_of(client, CHART.format("BSE:500999")) == (404, "no_prices")
        assert await error_of(client, CHART.format("NOSUCH")) == (404, "unknown_symbol")
        # A stored price is never replaced.
        assert (await client.get(f"/api/v1/{CHART.format('INFY')}")).json().get("label") is None
        assert fake.asked == ["TCS.NS", "RELIANCE.BO"]

        found = (await client.get("/api/v1/market/search?q=tcs")).json()["results"]
        assert [r["has_prices"] for r in found] == [False]
        ticket = {"symbol": "TCS", "side": "BUY", "quantity": 1}
        assert (await client.post("/api/v1/paper/orders", json=ticket)).status_code >= 400


@pytest.mark.parametrize("broken", [FakeYahoo(fail=OSError("refused")), FakeYahoo(seconds=0.5)])
async def test_an_error_or_a_slow_answer_means_no_price(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, broken: FakeYahoo
) -> None:
    monkeypatch.setattr(yahoo, "source", lambda: broken)
    monkeypatch.setattr(yahoo, "TIMEOUT_SECONDS", 0.05)
    prices = stored(tmp_path / "bars", date(2026, 12, 18))
    async with app_with(database_url, prices, *rows()) as client:
        await turn_on(client)
        assert await error_of(client, CHART.format("TCS")) == (404, "no_prices")
        assert broken.asked == ["TCS.NS"]


@pytest.mark.parametrize(
    ("who", "allowed"),
    [
        (Caller(kind="session", role=Role.ADMIN), True),
        (Caller(kind="local", role=Role.ADMIN), True),
        (Caller(kind="session", role=Role.ADMIN, user="asha", user_id="u2"), False),
        (Caller(kind="session", role=Role.ADMIN, organisation_id="another"), False),
        (Caller(kind="token", role=Role.ADMIN), False),
        (Caller(kind="session", role=Role.ADMIN, conversation="chat-1"), False),
    ],
)
def test_only_the_owner_at_the_screen_may_see_them(
    monkeypatch: pytest.MonkeyPatch, who: Caller, allowed: bool
) -> None:
    switched_on = SimpleNamespace(
        integrations=SimpleNamespace(is_on=lambda _: True),
        provider=SimpleNamespace(synthetic=False),
    )
    monkeypatch.setattr(yahoo, "caller", lambda: who)
    assert yahoo._may_ask(cast(Services, switched_on)) is allowed
