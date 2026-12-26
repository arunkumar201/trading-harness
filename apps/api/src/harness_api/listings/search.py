"""The list of shares, kept in memory and ranked in Python, so SQLite and PostgreSQL answer alike.

One index a process, read again when a sync has run. With made-up prices it holds the demo
companies and nothing else.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal, cast
from weakref import WeakKeyDictionary

from harness.domain import Instrument
from harness.market import MarketDataProvider, SyntheticProvider, listings
from harness_market import StoredHistory
from harness_research.india import NSE_LARGE_CAPS
from sqlalchemy import func, select

from harness_api import schemas
from harness_api.db import ListingRow, ListingSyncRow, Sessions
from harness_api.services import Services

Exchange = Literal["NSE", "BSE", "NYSE", "NASDAQ"]


@dataclass(frozen=True, slots=True)
class Entry:
    symbol: str
    exchange: str
    name: str
    isin: str | None
    scrip_code: str | None
    status: str
    ticker: str
    """This and the fields below are in lower case, as they are compared."""
    words: str
    exact: frozenset[str]
    """What names this share exactly: its ticker, ISIN and scrip code."""
    also: frozenset[str]
    """Its old tickers and the other names that people use."""


def _entry(
    symbol: str,
    exchange: str,
    name: str,
    ticker: str,
    *,
    isin: str | None = None,
    scrip_code: str | None = None,
    status: str = "listed",
    also: Iterable[str] = (),
) -> Entry:
    exact = frozenset(v.lower() for v in (ticker, isin, scrip_code) if v)
    return Entry(
        symbol,
        exchange,
        name,
        isin,
        scrip_code,
        status,
        ticker.lower(),
        name.lower(),
        exact,
        frozenset(v.lower() for v in also),
    )


def _rank(entry: Entry, query: str) -> int | None:
    """Lower is better, None is no match. A typed symbol beats a company that merely contains it."""
    if query in entry.exact:
        return 0
    if query in entry.also:
        return 1
    if entry.ticker.startswith(query):
        return 2
    if entry.words.startswith(query):
        return 3
    if f" {query}" in entry.words:
        return 4
    if query in entry.ticker:
        return 5
    return 6 if query in entry.words else None


class Index:
    def __init__(self, entries: list[Entry], source: str | None, as_of: date | None) -> None:
        self.entries = entries
        self.source = source
        self.as_of = as_of
        # A ticker can pass from a delisted share to a new one: the listed one has the symbol.
        self.by_symbol = {
            e.symbol: e for e in sorted(entries, key=lambda e: e.status != "delisted")
        }

    def find(self, text: str, exchange: str | None, limit: int) -> list[Entry]:
        """The best matches first, NSE before BSE on a tie, delisted shares last."""
        query = " ".join(text.lower().split())
        # "bse tcs" and "BSE:TCS" ask for one exchange. "bse" alone may be the start of a name.
        first, *rest = re.split(r"[:\s]+", query)
        exchanges = {"NSE", "BSE", *(entry.exchange for entry in self.entries)}
        named = first.upper() if rest and first.upper() in exchanges else None
        if named and any(entry.words.startswith(query) for entry in self.entries):
            named = None  # a company's own name, such as "BSE Limited"
        if named:
            query = " ".join(rest)
        if not query:
            return []
        found = []
        for entry in self.entries:
            if (exchange and entry.exchange != exchange) or (named and entry.exchange != named):
                continue
            score = _rank(entry, query)
            if score is not None:
                key = (
                    entry.status == "delisted",
                    score,
                    entry.ticker,
                    entry.exchange != "NSE",
                    entry.symbol,
                )
                found.append((key, entry))
        found.sort(key=lambda pair: pair[0])
        return [entry for _, entry in found[:limit]]


@dataclass
class _Kept:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    stamp: int | None = None
    """The newest sync that the index has seen."""
    index: Index | None = None
    dates: Mapping[str, date] = field(default_factory=dict)
    dates_until: float = 0.0


_kept: WeakKeyDictionary[Sessions, _Kept] = WeakKeyDictionary()


def _of(app: Services) -> _Kept:
    kept = _kept.get(app.sessions)
    if kept is None:
        kept = _kept[app.sessions] = _Kept()
    return kept


async def current(app: Services) -> Index:
    """The index for the caller. The US shares are only in that of a customer who has them."""
    index = await _shared(app)
    abroad = await app.us.instruments()
    if not abroad:
        return index
    return Index([*index.entries, *map(_listed, abroad)], index.source, index.as_of)


async def _shared(app: Services) -> Index:
    """The index of this process, built again if a sync has run since."""
    kept = _of(app)
    async with kept.lock:
        if app.provider.synthetic:
            if kept.index is None:
                kept.index = _demo(app.provider)
            return kept.index
        async with app.sessions() as session:
            stamp = await session.scalar(select(func.max(ListingSyncRow.id)))
        if kept.index is None or kept.stamp != stamp:
            kept.index = await _read(app.sessions)
            kept.stamp = stamp
            kept.dates_until = 0.0
        return kept.index


def _demo(provider: MarketDataProvider) -> Index:
    return Index([_listed(i) for i in listings(provider)], None, None)


def _listed(i: Instrument) -> Entry:
    return _entry(i.symbol, i.exchange, i.name, i.symbol.rpartition(":")[2], isin=i.isin)


async def _read(sessions: Sessions) -> Index:
    row, sync = ListingRow, ListingSyncRow
    newest = select(func.max(sync.id)).where(sync.result == "ok").group_by(sync.exchange)
    async with sessions() as session:
        rows = (
            await session.execute(
                select(
                    row.symbol,
                    row.exchange,
                    row.name,
                    row.ticker,
                    row.isin,
                    row.scrip_code,
                    row.status,
                    row.old_tickers,
                ).order_by(row.last_seen, row.id)
            )
        ).all()
        syncs = (
            await session.execute(select(sync.source, sync.file_date).where(sync.id.in_(newest)))
        ).all()
    return await asyncio.to_thread(
        _build,
        [tuple(r) for r in rows],
        ", ".join(sorted({s.source for s in syncs})) or None,
        # The older of the two exchanges' files: the list is no newer than that.
        min((s.file_date for s in syncs), default=None),
    )


def _build(rows: list[tuple[Any, ...]], source: str | None, as_of: date | None) -> Index:
    # The common names are written by NSE symbol; the ISIN carries them to the BSE listing.
    common = {
        isin: NSE_LARGE_CAPS[ticker][1]
        for _, exchange, _, ticker, isin, *_ in rows
        if exchange == "NSE" and ticker in NSE_LARGE_CAPS
    }
    entries = [
        _entry(
            symbol,
            exchange,
            name,
            ticker,
            isin=isin,
            scrip_code=scrip_code,
            status=status,
            also=(*old_tickers, *common.get(isin, ())),
        )
        for symbol, exchange, name, ticker, isin, scrip_code, status, old_tickers in rows
    ]
    return Index(entries, source, as_of)


async def price_dates(app: Services, index: Index) -> Mapping[str, date]:
    """The last day of every symbol that has a stored real price. Kept for a short while."""
    kept = _of(app)
    if time.monotonic() >= kept.dates_until:
        kept.dates = await asyncio.to_thread(_price_dates, app.provider, index)
        kept.dates_until = time.monotonic() + app.settings.market_cache_seconds
    return kept.dates


def _price_dates(provider: MarketDataProvider, index: Index) -> Mapping[str, date]:
    if provider.synthetic or not isinstance(provider, StoredHistory):
        return {}
    dates = provider.last_dates()  # NSE, by app symbol
    by_code = provider.bse.last_dates()
    for symbol, entry in index.by_symbol.items():
        if entry.exchange == "BSE" and entry.scrip_code in by_code:
            dates[symbol] = by_code[entry.scrip_code]
    return dates


async def stored_bse(app: Services, symbol: str) -> tuple[StoredHistory, str] | None:
    """Where the stored bars of ``BSE:INFY`` are: BSE's history, under the scrip code."""
    provider = app.provider
    if not symbol.startswith("BSE:") or provider.synthetic:
        return None
    if not isinstance(provider, StoredHistory):
        return None
    entry = (await current(app)).by_symbol.get(symbol)
    if entry is None or entry.scrip_code is None:
        return None
    return provider.bse, entry.scrip_code


def view(entry: Entry, dates: Mapping[str, date]) -> schemas.ListingView:
    last = dates.get(entry.symbol)
    return schemas.ListingView(
        symbol=entry.symbol,
        name=entry.name,
        exchange=cast(Exchange, entry.exchange),
        isin=entry.isin,
        scrip_code=entry.scrip_code,
        status="delisted" if entry.status == "delisted" else "listed",
        has_prices=last is not None,
        last_price_date=last,
    )


def directory(app: Services, index: Index) -> schemas.ListingDirectory:
    return schemas.ListingDirectory(
        source=index.source,
        as_of=index.as_of,
        count=len(index.entries),
        synthetic=app.provider.synthetic,
    )


def demo_symbols() -> frozenset[str]:
    """The made-up companies, to tell them from real ones."""
    return frozenset(i.symbol for i in listings(SyntheticProvider()))
