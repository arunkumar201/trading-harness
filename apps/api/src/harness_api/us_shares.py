"""Which customer has the made-up US shares, and what the markets it has are doing now.

This is the one place that decides whether a US share exists for whoever asks: the accounts, lists,
search, charts and the chat all ask here. It takes three things. The server opens the market
(``US_SAMPLE_MARKET=true``), its Indian prices are made up too, so that a made-up share never stands
beside a real one, and an admin of the organisation has switched it on.

Rankings, forecasts, leads and the screener don't ask. They read the Indian price list, which has no
US share in it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from harness.abroad import Rates
from harness.calendar import CalendarGap
from harness.domain import Clock, Instrument
from harness.market import MarketDataProvider
from harness.markets import MARKETS, US_MARKETS, Market, market_abroad
from harness_market import MarketCalendar
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import Audit
from harness_api.core.usa import AmericanMarket, SampleRates, american_markets
from harness_api.db import OrganisationRow, Sessions
from harness_api.http import ApiError
from harness_api.tenancy import current_organisation

SWITCHED = "organisation.us_shares"
_NOT_HERE = (
    "This server has no US market. It needs US_SAMPLE_MARKET=true in its settings, and made-up "
    "prices for the Indian shares too."
)


@dataclass(frozen=True, slots=True)
class Switch:
    on: bool
    available: bool
    why_not: str | None


@dataclass(frozen=True, slots=True)
class MarketNow:
    """The fields of ``schemas.MarketNow``."""

    code: str
    name: str
    country: str
    currency: str
    time_zone: str
    state: Literal["open", "closed", "unknown"]
    holiday: str | None
    closes_at: datetime | None
    opens_at: datetime | None
    sample: bool


class UsShares:
    def __init__(self, sessions: Sessions, provider: MarketDataProvider, clock: Clock) -> None:
        self._sessions = sessions
        self._clock = clock
        self._sample = provider.synthetic
        self._markets = american_markets(clock) if self._sample else {}
        self.rates: Rates | None = SampleRates(clock) if self._sample else None
        """Also while the market is closed: an account may have dollars from before."""

    async def open_to(self, session: AsyncSession) -> Mapping[str, AmericanMarket]:
        """The US markets of the caller's organisation, by code. Empty unless it has them."""
        if not self._markets:
            return {}
        on = await session.scalar(
            select(OrganisationRow.us_shares).where(OrganisationRow.id == current_organisation())
        )
        return self._markets if on else {}

    async def open(self) -> Mapping[str, AmericanMarket]:
        if not self._markets:
            return {}
        async with self._sessions() as session:
            return await self.open_to(session)

    async def market_of(self, symbol: str) -> AmericanMarket | None:
        """The market of a US share, if the caller's organisation has it."""
        market = market_abroad(symbol)
        return None if market is None else (await self.open()).get(market.code)

    async def instruments(self) -> list[Instrument]:
        return [each for market in (await self.open()).values() for each in market.instruments()]

    # --- the switch -----------------------------------------------------------------------------

    async def settings(self) -> Switch:
        async with self._sessions() as session:
            row = await session.get_one(OrganisationRow, current_organisation())
        return Switch(row.us_shares, available=bool(self._markets), why_not=self._why_not())

    def _why_not(self) -> str | None:
        return None if self._markets else _NOT_HERE

    async def switch(self, on: bool, audit: Audit) -> None:
        """It counts from the next use of each account. Shares that are held then stay, and can't be
        traded while the market is off."""
        if on and (why_not := self._why_not()) is not None:
            raise ApiError(409, "conflict", why_not)
        async with self._sessions.begin() as session:
            row = await session.get_one(
                OrganisationRow, current_organisation(), with_for_update=True
            )
            if row.us_shares == on:
                return
            await audit.add(
                session, SWITCHED, target=row.slug, before={"on": not on}, after={"on": on}
            )
            await session.execute(
                update(OrganisationRow).where(OrganisationRow.id == row.id).values(us_shares=on)
            )

    # --- the markets now ------------------------------------------------------------------------

    async def markets(self) -> list[MarketNow]:
        """Those that the caller's organisation has, the Indian ones first."""
        now, abroad = self._clock(), await self.open()
        return [
            *(
                _now(m, MarketCalendar(exchange=m.code), now, self._sample)
                for m in MARKETS.values()
            ),
            *(_now(US_MARKETS[code], m.rules.calendar, now, True) for code, m in abroad.items()),
        ]


def _now(market: Market, calendar: MarketCalendar, now: datetime, sample: bool) -> MarketNow:
    today = now.astimezone(market.time_zone).date()
    session = opens_at = None
    state: Literal["open", "closed", "unknown"] = "unknown"
    try:
        session = calendar.session(today)
        is_open = session is not None and session.open <= now < session.close
        state = "open" if is_open else "closed"
        following = session
        if session is None or now >= session.open:
            following = calendar.session(calendar.add_sessions(today, 1))
        opens_at = None if following is None else following.open
    except CalendarGap:  # no holiday list for this year, or for the next one
        pass
    return MarketNow(
        code=market.code,
        name=market.name,
        country=market.country,
        currency=market.currency,
        time_zone=market.time_zone.key,
        state=state,
        holiday=calendar.holiday(today) if session is None else None,
        closes_at=session.close if session is not None and state == "open" else None,
        opens_at=opens_at,
        sample=sample,
    )


__all__ = ["MarketNow", "Switch", "UsShares"]
