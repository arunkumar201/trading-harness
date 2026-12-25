"""``/market/search`` and ``/market/listings`` over stored rows, on SQLite or PostgreSQL."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from api_support import Client, check_documented
from harness_api.app import create_app
from harness_api.db import ListingRow, ListingSyncRow
from harness_api.services import Overrides
from harness_api.settings import Settings
from harness_market import BarStore, InstrumentId, StoredHistory, TimeBar
from harness_market.session import IST, OPEN

DAY = date(2026, 12, 18)

# (exchange, symbol, name, isin, more)
ROWS: list[tuple[str, str, str, str, dict[str, Any]]] = [
    ("NSE", "RELIANCE", "Reliance Industries Limited", "INE000A01011", {}),
    ("BSE", "BSE:RELIANCE", "Reliance Industries Ltd", "INE000A01011", {"scrip_code": "500325"}),
    ("NSE", "RELINFRA", "Reliance Infrastructure Limited", "INE000B01019", {}),
    ("NSE", "NEWNAME", "Newname Foods Limited", "INE000C01017", {"old_tickers": ["OLDNAME"]}),
    ("NSE", "TCS", "Tata Consultancy Services Limited", "INE000D01015", {}),
    ("BSE", "BSE:TCS", "Tata Consultancy Services Ltd", "INE000D01015", {"scrip_code": "532540"}),
    ("NSE", "TCSX", "Gone Company Limited", "INE000E01012", {"status": "delisted"}),
    ("NSE", "ABTCS", "Abacus Limited", "INE000F01019", {}),
    ("NSE", "MONEYCO", "Steady Reliance Finance Limited", "INE000G01017", {}),
]


def _listing(number: int, exchange: str, symbol: str, name: str, isin: str, **more: Any) -> Any:
    return ListingRow(
        id=f"id{number}",
        exchange=exchange,
        symbol=symbol,
        ticker=symbol.rpartition(":")[2],
        isin=isin,
        name=name,
        series="EQ" if exchange == "NSE" else "A",
        board="main",
        first_seen=DAY,
        last_seen=DAY,
        missed_syncs=0,
        source="upstox",
        **{"scrip_code": None, "status": "listed", "old_tickers": [], **more},
    )


def _sync(exchange: str, file_date: date = DAY) -> ListingSyncRow:
    return ListingSyncRow(
        at=datetime.now(UTC),
        exchange=exchange,
        source="upstox",
        file_date=file_date,
        counts={},
        result="ok",
        detail="",
    )


async def _add(client: Client, *rows: Any) -> None:
    async with client.services.sessions() as session:
        session.add_all(rows)
        await session.commit()


@asynccontextmanager
async def _real(database_url: str, folder: Path, **settings: Any) -> AsyncIterator[Client]:
    """The app with stored real prices, where RELIANCE alone has one."""
    store = BarStore(folder / "market", synthetic=False)
    value = Decimal(100)
    start = datetime.combine(DAY, OPEN, IST)
    stock = InstrumentId.of("RELIANCE", "NSE")
    store.write([TimeBar(stock, "1d", start, value, value, value, value, 100, "test")])
    app = create_app(
        Settings(database_url=database_url, **settings),
        Overrides(provider=StoredHistory(store), warm_up=False),
    )
    async with (
        app.router.lifespan_context(app),
        Client(transport=httpx.ASGITransport(app), base_url="http://localhost") as client,
    ):
        client.services = app.state.services
        yield client


@pytest.fixture
async def real(database_url: str, tmp_path: Path) -> AsyncIterator[Client]:
    async with _real(database_url, tmp_path) as client:
        rows = [_listing(n, *row[:4], **row[4]) for n, row in enumerate(ROWS)]
        await _add(client, *rows, _sync("NSE"), _sync("BSE", date(2026, 12, 17)))
        yield client


async def _search(client: Client, q: str, **params: Any) -> list[str]:
    reply = await client.get("/api/v1/market/search", params={"q": q, **params})
    assert reply.status_code == 200, reply.text
    return [r["symbol"] for r in reply.json()["results"]]


async def test_ranking(real: Client) -> None:
    # Ticker prefix (NSE first on a tie), then a later word of a name.
    assert await _search(real, "reli") == ["RELIANCE", "BSE:RELIANCE", "RELINFRA", "MONEYCO"]
    assert await _search(real, "  ReLiAnCe  ") == [
        "RELIANCE",
        "BSE:RELIANCE",
        "RELINFRA",
        "MONEYCO",
    ]
    # Exact ticker, then the ticker that contains it, and the delisted share last.
    assert await _search(real, "tcs") == ["TCS", "BSE:TCS", "ABTCS", "TCSX"]
    assert await _search(real, "") == [] and await _search(real, "nothing like it") == []


async def test_codes_old_tickers_and_common_names(real: Client) -> None:
    assert await _search(real, "500325") == ["BSE:RELIANCE"]
    assert await _search(real, "ine000a01011") == ["RELIANCE", "BSE:RELIANCE"]
    assert await _search(real, "oldname") == ["NEWNAME"]
    # A name of harness_research.india, which also finds the company's BSE listing.
    assert await _search(real, "RIL") == ["RELIANCE", "BSE:RELIANCE"]


async def test_exchange_and_limit(real: Client) -> None:
    for typed in ("bse tcs", "BSE:TCS"):
        assert await _search(real, typed) == ["BSE:TCS"]
    assert await _search(real, "tcs", exchange="BSE") == ["BSE:TCS"]
    assert await _search(real, "bse tcs", exchange="NSE") == []
    assert await _search(real, "reli", limit=2) == ["RELIANCE", "BSE:RELIANCE"]
    await _add(
        real,
        *(
            _listing(100 + n, "NSE", f"MANY{n:02}", f"Many {n} Limited", f"INE{n:04}01010")
            for n in range(60)
        ),
        _sync("NSE"),  # a new sync, so the index is read again
    )
    assert len(await _search(real, "many")) == 10
    assert len(await _search(real, "many", limit=50)) == 50
    for params in ({"limit": 51}, {"limit": 0}, {"exchange": "MCX"}, {"q": "x" * 101}):
        reply = await real.get("/api/v1/market/search", params={"q": "tcs", **params})
        assert reply.status_code == 422, params


async def test_what_a_result_says(real: Client) -> None:
    body = (await real.get("/api/v1/market/search", params={"q": "reliance"})).json()
    assert body["directory"] == {
        "source": "upstox",
        "as_of": "2026-12-17",  # the older of the two exchanges
        "count": len(ROWS),
        "synthetic": False,
    }
    first, second = body["results"][:2]
    assert first == {
        "symbol": "RELIANCE",
        "name": "Reliance Industries Limited",
        "exchange": "NSE",
        "isin": "INE000A01011",
        "scrip_code": None,
        "status": "listed",
        "has_prices": True,
        "last_price_date": "2026-12-18",
    }
    assert (second["has_prices"], second["last_price_date"]) == (False, None)
    assert second["scrip_code"] == "500325"


async def test_lookup(real: Client) -> None:
    reply = await real.get(
        "/api/v1/market/listings",
        params={"symbols": "bse:tcs, RELIANCE,NOSUCH,ZELQORA,BSE:ZELQORA,TCSX,RELIANCE"},
    )
    body = reply.json()
    assert [r["symbol"] for r in body["listings"]] == ["BSE:TCS", "RELIANCE", "TCSX"]
    assert [r["has_prices"] for r in body["listings"]] == [False, True, False]
    assert body["listings"][2]["status"] == "delisted"
    assert body["invented"] == ["ZELQORA", "BSE:ZELQORA"]
    many = ",".join(f"S{n}" for n in range(101))
    refused = await real.get("/api/v1/market/listings", params={"symbols": many})
    check_documented(refused)
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "invalid_request"
    assert (await real.get("/api/v1/market/listings")).status_code == 422


async def test_nothing_synced_yet(database_url: str, tmp_path: Path) -> None:
    async with _real(database_url, tmp_path) as client:
        body = (await client.get("/api/v1/market/search", params={"q": "reliance"})).json()
        assert body == {
            "results": [],
            "directory": {"source": None, "as_of": None, "count": 0, "synthetic": False},
        }


async def test_made_up_prices_search_the_demo_companies_only(client: Client) -> None:
    await _add(client, _listing(0, *ROWS[0][:4]), _sync("NSE"))
    body = (await client.get("/api/v1/market/search", params={"q": "zelqora"})).json()
    assert [r["symbol"] for r in body["results"]] == ["ZELQORA", "BSE:ZELQORA"]
    assert all(not r["has_prices"] for r in body["results"])
    assert body["directory"]["synthetic"] is True
    assert await _search(client, "reliance") == []
    looked = (await client.get("/api/v1/market/listings", params={"symbols": "ZELQORA"})).json()
    assert looked["invented"] == [] and len(looked["listings"]) == 1


async def test_a_company_name_that_starts_like_an_exchange(real: Client) -> None:
    await _add(real, _listing(200, "NSE", "BSE", "BSE Limited", "INE118H01025"), _sync("NSE"))
    assert await _search(real, "bse limited") == ["BSE"]
    assert await _search(real, "bse tcs") == ["BSE:TCS"]
