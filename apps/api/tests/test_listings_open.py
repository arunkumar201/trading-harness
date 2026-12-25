"""Opening a listed share that has no stored price, with real prices."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
from api_support import Client
from harness.connectors import MarketConnector
from harness.market import SyntheticProvider
from harness.tools import Health
from harness_api.app import create_app
from harness_api.db import ListingRow
from harness_api.services import Overrides
from harness_api.settings import Settings
from harness_market import BarStore, InstrumentId, StoredHistory, TimeBar
from harness_market.session import IST, OPEN


def stored(folder: Path, *days: date) -> StoredHistory:
    """Real prices of INFY alone, on these days."""
    store = BarStore(folder, synthetic=False)
    infy, value = InstrumentId.parse("NSE:INFY"), Decimal(1500)
    store.write(
        TimeBar(infy, "1d", datetime.combine(day, OPEN, IST), value, value, value, value, 1, "test")
        for day in days
    )
    return StoredHistory(store)


def stored_on_bse(folder: Path, code: str, *days: date) -> None:
    """BSE's files name a stock by its scrip code, so its bars are stored that way."""
    bse, value = InstrumentId.parse(f"BSE:{code}"), Decimal(1490)
    BarStore(folder, synthetic=False).write(
        TimeBar(bse, "1d", datetime.combine(day, OPEN, IST), value, value, value, value, 1, "test")
        for day in days
    )


def listed(symbol: str, scrip_code: str | None = None) -> ListingRow:
    exchange, _, ticker = symbol.rpartition(":")
    day = date(2026, 12, 18)
    return ListingRow(
        id=symbol,
        exchange=exchange or "NSE",
        symbol=symbol,
        ticker=ticker,
        scrip_code=scrip_code,
        isin=f"INE{symbol[-4:]:0>6}010",
        name=f"{ticker} Limited",
        series="EQ",
        board="main",
        status="listed",
        first_seen=day,
        last_seen=day,
        missed_syncs=0,
        old_tickers=[],
        source="test",
    )


@asynccontextmanager
async def app_with(
    database_url: str, provider: StoredHistory | SyntheticProvider, *rows: str | ListingRow
) -> AsyncIterator[Client]:
    app = create_app(
        Settings(database_url=database_url, live_sample_ticks_per_second=0),
        Overrides(provider=provider, warm_up=False),
    )
    async with (
        app.router.lifespan_context(app),
        Client(transport=httpx.ASGITransport(app), base_url="http://localhost") as client,
    ):
        async with app.state.services.sessions.begin() as session:
            session.add_all(listed(row) if isinstance(row, str) else row for row in rows)
        yield client


async def error_of(client: Client, path: str) -> tuple[int, str]:
    reply = await client.get(f"/api/v1/{path}")
    return reply.status_code, reply.json()["error"]["code"]


async def test_bars_say_whether_the_share_is_listed(database_url: str, tmp_path: Path) -> None:
    prices = stored(tmp_path / "bars", date(2026, 12, 17), date(2026, 12, 18))
    async with app_with(database_url, prices, "INFY", "TCS", "BSE:INFY") as client:
        assert (await client.get("/api/v1/market/bars/INFY")).status_code == 200
        for symbol in ("TCS", "nse:tcs", "BSE:INFY"):
            assert await error_of(client, f"market/bars/{symbol}") == (404, "no_prices")
        assert await error_of(client, "market/bars/NOSUCH") == (404, "unknown_symbol")


async def test_indicators_read_the_prices_of_the_chart(database_url: str, tmp_path: Path) -> None:
    prices = stored(tmp_path / "bars", date(2026, 12, 17), date(2026, 12, 18))
    stored_on_bse(tmp_path / "bars", "500209", date(2026, 12, 18))
    rows = ("INFY", "TCS", listed("BSE:INFY", "500209"), "BSE:TCS")
    async with app_with(database_url, prices, *rows) as client:
        path = "market/indicators/{}?indicator=sma:length=1"
        for symbol, closes in (("INFY", [1500, 1500]), ("BSE:INFY", [1490])):
            found = (await client.get(f"/api/v1/{path.format(symbol)}")).json()
            assert found["symbol"] == symbol
            assert found["indicators"][0]["lines"]["value"] == closes
        for symbol in ("TCS", "BSE:TCS"):
            assert await error_of(client, path.format(symbol)) == (404, "no_prices")
        assert await error_of(client, path.format("NOSUCH")) == (404, "unknown_symbol")


async def test_a_paper_order_for_an_unpriced_share_is_refused(
    database_url: str, tmp_path: Path
) -> None:
    prices = stored(tmp_path / "bars", date(2026, 12, 18))
    async with app_with(database_url, prices, "TCS") as client:
        ticket = {"symbol": "TCS", "side": "BUY", "quantity": 1}
        reply = await client.post("/api/v1/paper/orders", json=ticket)
        assert reply.status_code >= 400, reply.text
        assert (await client.get("/api/v1/paper/orders")).json()["orders"] == []


async def test_with_no_price_stored_at_all(database_url: str, tmp_path: Path) -> None:
    async with app_with(database_url, stored(tmp_path / "bars"), "TCS") as client:
        reply = await client.get("/api/v1/market/instruments")
        assert reply.status_code == 200
        assert reply.json()["instruments"] == [] and reply.json()["meta"]["as_of"] is None
        assert await error_of(client, "market/bars/TCS") == (404, "no_prices")
        assert await error_of(client, "market/bars/NOSUCH") == (404, "unknown_symbol")
        for path in ("market/overview", "market/screener"):
            assert await error_of(client, path) == (400, "no_prices_loaded"), path


async def test_the_paper_account_can_be_stopped_before_any_price_is_loaded(
    database_url: str, tmp_path: Path
) -> None:
    async with app_with(database_url, stored(tmp_path / "bars"), "TCS") as client:
        account = (await client.get("/api/v1/paper/account")).json()
        assert (account["cash"], account["positions"]) == (account["starting_cash"], [])
        stop = {"engaged": True, "reason": "not yet"}
        reply = await client.post("/api/v1/paper/kill-switch", json=stop)
        assert reply.json()["trading_state"] == "HALTED"

        stored(tmp_path / "bars", date(2026, 12, 17), date(2026, 12, 18))  # prices arrive
        account = (await client.get("/api/v1/paper/account")).json()
        assert (account["as_of"], account["trading_state"]) == ("2026-12-18", "HALTED")
        # The made-up first day of an account with no price is in no figure.
        performance = (await client.get("/api/v1/paper/performance")).json()
        assert performance["since"] == "2026-12-18"


async def test_before_the_first_sync_it_says_no_prices_are_loaded(
    database_url: str, tmp_path: Path
) -> None:
    async with app_with(database_url, stored(tmp_path / "bars")) as client:
        assert await error_of(client, "market/bars/RELIANCE") == (400, "no_prices_loaded")


async def test_made_up_prices_have_no_list_beside_them(database_url: str) -> None:
    async with app_with(database_url, SyntheticProvider(), "TCS2") as client:
        assert await error_of(client, "market/bars/TCS2") == (404, "unknown_symbol")


async def test_a_bse_share_is_read_by_its_scrip_code(database_url: str, tmp_path: Path) -> None:
    prices = stored(tmp_path / "bars", date(2026, 12, 18))
    stored_on_bse(tmp_path / "bars", "500209", date(2026, 12, 16), date(2026, 12, 17))
    async with app_with(database_url, prices, listed("BSE:INFY", "500209")) as client:
        reply = await client.get("/api/v1/market/bars/BSE:INFY")
        assert reply.status_code == 200, reply.text
        assert reply.json()["symbol"] == "BSE:INFY" and len(reply.json()["bars"]) == 2
        found = (await client.get("/api/v1/market/search?q=500209")).json()["results"]
        assert [(r["symbol"], r["has_prices"], r["last_price_date"]) for r in found] == [
            ("BSE:INFY", True, "2026-12-17")
        ]
        priced = (await client.get("/api/v1/market/instruments")).json()["instruments"]
        assert [i["symbol"] for i in priced] == ["INFY"]
        ticket = {"symbol": "BSE:INFY", "side": "BUY", "quantity": 1}
        assert (await client.post("/api/v1/paper/orders", json=ticket)).status_code >= 400


async def test_an_empty_price_store_is_not_an_old_price(tmp_path: Path) -> None:
    health, said = await MarketConnector(stored(tmp_path / "bars")).status()
    assert health is Health.NOT_CONFIGURED and said.startswith("No daily prices loaded yet.")
