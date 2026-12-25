"""The owner's optional backup for a listed share with no stored price: Yahoo Finance.

Unofficial, for one person's private use, and for the chart alone. One stock a request, kept for
15 minutes in the cache and never written to the price store, so nothing else can read it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta

import structlog
from harness.market import Bar, DataMeta
from harness_market import InstrumentId
from harness_market.providers.vibe import VibeSource
from harness_market.session import IST

from harness_api.context import FIRST_ORGANISATION, OWNER, caller
from harness_api.http import dumps
from harness_api.integrations.catalogue import yahoo_prices
from harness_api.listings.search import current
from harness_api.services import Services

log = structlog.get_logger("harness_api.listings")

KEEP_SECONDS = 15 * 60
TIMEOUT_SECONDS = 10.0
MOST_DAYS = 1100
SOURCE = "Yahoo Finance, unofficial, may be delayed"

source: Callable[[], VibeSource] = VibeSource.yahoo
"""Where the bars come from. Tests put a stand-in here."""


def _may_ask(app: Services) -> bool:
    """Switched on, real prices, and the owner at the screen: nobody else may see these."""
    who = caller()
    return (
        app.integrations.is_on(yahoo_prices.ID)
        and not app.provider.synthetic
        and who.is_person
        and who.owner == OWNER
        and who.organisation_id == FIRST_ORGANISATION
    )


async def backup_bars(app: Services, symbol: str, days: int) -> bytes | None:
    """A ``BarSeries`` ready to send, or ``None`` for "no price"."""
    if not _may_ask(app):
        return None
    entry = (await current(app)).by_symbol.get(symbol)
    if entry is None or entry.status == "delisted":
        return None
    exchange, _, ticker = symbol.rpartition(":")
    if ticker == entry.scrip_code:  # Yahoo knows BSE's shares by ticker, not by scrip code
        return None
    days = min(days, MOST_DAYS)
    key = f"yahoo:{symbol}:{days}"
    kept = await app.cache.get(key)
    if kept is None:
        kept = await _ask(InstrumentId.of(ticker, exchange or "NSE"), symbol, days)
        await app.cache.set(key, kept, KEEP_SECONDS)  # a failure too, so Yahoo isn't hammered
    return kept or None


async def _ask(instrument: InstrumentId, symbol: str, days: int) -> bytes:
    """Empty when there is nothing to show."""
    today = datetime.now(IST).date()
    since = today - timedelta(days=days)
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            found = await asyncio.to_thread(lambda: source().daily([instrument], since, today))
    except Exception as error:  # no network, a refusal, a changed answer or no loader
        log.warning("yahoo_failed", error=type(error).__name__)
        return b""
    if not found:
        return b""
    bars = [
        Bar(
            date=b.start.astimezone(IST).date(),
            open=float(b.open),
            high=float(b.high),
            low=float(b.low),
            close=float(b.close),
            volume=b.volume,
        )
        for b in sorted(found, key=lambda b: b.start)
    ]
    last = bars[-1].date
    meta = DataMeta(source=SOURCE, as_of=last, adjusted=True, synthetic=False, issues=[])
    label = f"{SOURCE}, {last.day} {last:%b %Y}"
    return dumps(
        {
            "symbol": symbol,
            "interval": "1d",
            "bars": bars,
            "currency": "INR",
            "meta": meta,
            "label": label,
        }
    )
