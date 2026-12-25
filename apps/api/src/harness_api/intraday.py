"""Fills waiting paper orders from the sample prices, also while the market is shut.

``PaperAccount.match`` decides about each fill, with the same limits as at a close. This module only
hands it the newest sample prices, and says which session they belong to: the open one, or a
practice session on the last trading day. Nothing here ever uses real prices, and without a feed an
order waits for the next close, as before.

The process that writes the account runs it: ``core``, or the API where there is no ``core``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from datetime import UTC, datetime, timedelta

import structlog
from harness.calendar import IST
from harness.domain import Clock
from harness.intraday import OpenSession, Trade
from harness.market import MarketDataProvider
from harness.markets import market_abroad
from harness.tools import ToolError
from harness_market import Flag, InstrumentId, MarketFeed, Phase, Quality, Quote
from harness_market.providers import practice_clock
from sqlalchemy.exc import SQLAlchemyError

from harness_api.context import Caller, acting_as
from harness_api.http import ApiError
from harness_api.market.channel import QuoteReader, connect
from harness_api.market.feed import SampleSessions
from harness_api.paper import PaperService
from harness_api.settings import Settings

log = structlog.get_logger("harness_api.intraday")

LOOK_SECONDS = 1.0
_FRESH = timedelta(seconds=30)
_APART = timedelta(minutes=1)  # a feed whose clock is further off than this is a practice session


class SampleTrades:
    """The newest sample price of each stock, as trades by the clock of the account."""

    def __init__(self, feed: MarketFeed | SampleSessions | QuoteReader, clock: Clock) -> None:
        self._feed = feed
        self._clock = clock

    def session(self) -> OpenSession | None:
        """The session that these prices are from. None while none come in."""
        # A copy: the feed may add a stock meanwhile.
        newest = max(
            tuple(self._feed.hub.latest.values()), key=lambda q: q.received_ts, default=None
        )
        if newest is None or not self._usable(newest):
            return None
        ahead = self._feed.clock() - datetime.now(UTC)
        return OpenSession(newest.exchange_ts.astimezone(IST).date(), practice=abs(ahead) > _APART)

    def of(self, symbols: Iterable[str]) -> dict[str, Trade]:
        found = {}
        for symbol in symbols:
            if market_abroad(symbol) is not None:
                continue  # the feed is India's
            name = InstrumentId.of(symbol)
            quote = self._feed.hub.latest.get(name)
            if quote is None or not self._usable(quote):
                continue
            if self._feed.quality(name) is not Quality.SIMULATED:
                continue
            # The feed has a clock of its own, so only the age of a price means the same here.
            age = self._feed.clock() - quote.received_ts
            found[symbol] = Trade(quote.price, self._clock() - age)
        return found

    def _usable(self, quote: Quote) -> bool:
        age = self._feed.clock() - quote.received_ts
        return (
            Flag.SYNTHETIC in quote.flags
            and quote.phase is Phase.CONTINUOUS
            and timedelta(0) <= age <= _FRESH
        )


def sample_trades(
    provider: MarketDataProvider,
    settings: Settings,
    feed: MarketFeed | SampleSessions | QuoteReader | None,
    clock: Clock,
) -> SampleTrades | None:
    """None where orders fill at closes only: with real prices, no feed, or when switched off."""
    if feed is None or not provider.synthetic or not settings.practice_fills:
        return None
    return SampleTrades(feed, clock)


def heard_prices(provider: MarketDataProvider, settings: Settings) -> QuoteReader | None:
    """For ``core``: the sample prices of the market process, the ones that people see."""
    if (
        not provider.synthetic
        or not settings.practice_fills
        or settings.live_sample_ticks_per_second <= 0
    ):
        return None
    if settings.redis_url is None:
        log.info("practice_fills_off", reason="no Redis, so core hears no live prices")
        return None
    try:
        return QuoteReader(connect(settings.redis_url.get_secret_value()), practice_clock())
    except ToolError as error:  # no holiday list for this year
        log.warning("practice_fills_off", reason=str(error))
        return None


async def fill_orders(accounts: Callable[[], Awaitable[Iterable[PaperService]]]) -> None:
    """Until cancelled. For the API, where it writes the accounts itself."""
    while True:
        await asyncio.sleep(LOOK_SECONDS)
        try:
            trading = await accounts()
        except (SQLAlchemyError, OSError) as error:
            log.warning("accounts_unreadable", error=type(error).__name__)
            continue
        for paper in trading:
            with acting_as(Caller("system", organisation_id=paper.organisation_id)):
                try:
                    await paper.match()
                except (ApiError, ToolError, SQLAlchemyError, OSError) as error:
                    log.warning("fills_missed", error=type(error).__name__)  # tried again
                except Exception:
                    log.exception("fills_failed")


__all__ = ["LOOK_SECONDS", "SampleTrades", "fill_orders", "heard_prices", "sample_trades"]
