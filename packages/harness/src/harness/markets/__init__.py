"""What a market is: its currency, hours, time zone and settlement. Ask here, don't assume India.

Trading days and holidays stay in :mod:`harness.calendar`, and those of the US exchanges in
``harness_market.session``. The US market has made-up shares only. It is closed unless the setting
``US_SAMPLE_MARKET`` is ``true``. Then a practice account that is given the market takes orders
there.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import time
from decimal import Decimal
from types import MappingProxyType
from zoneinfo import ZoneInfo

from harness.domain import RUPEES, InstrumentId, us_market_open


@dataclass(frozen=True, slots=True)
class Market:
    code: str
    """The part of an instrument id before the colon."""
    name: str
    country: str
    """ISO 3166 code of two letters."""
    currency: str
    """ISO 4217 code of three letters."""
    time_zone: ZoneInfo
    opens: time
    """Start of the normal session, in ``time_zone``. ``closes`` is its end."""
    closes: time
    settlement_days: int
    """Trading days from a trade to its settlement."""
    real_prices_allowed: bool
    """False: prices may only be shown as samples."""
    price_step: Decimal | None = None
    """The smallest change in price. None when each share has its own."""
    takes_orders: bool = True
    """False: only an account that is given the market takes orders there, for practice."""
    same_day_selling: bool = False
    """Whether shares can be sold on the day they were bought."""
    daily_band: bool = True
    """Whether a share may move only so far from its last close in a day."""


def _indian(code: str, name: str) -> Market:
    return Market(
        code=code,
        name=name,
        country="IN",
        currency="INR",
        time_zone=ZoneInfo("Asia/Kolkata"),
        opens=time(9, 15),
        closes=time(15, 30),
        settlement_days=1,
        # The exchanges require an agreement to pass prices on, and there is none yet.
        real_prices_allowed=False,
    )


def _american(code: str, name: str) -> Market:
    return Market(
        code=code,
        name=name,
        country="US",
        currency="USD",
        time_zone=ZoneInfo("America/New_York"),
        opens=time(9, 30),
        closes=time(16, 0),
        settlement_days=1,
        real_prices_allowed=False,
        # Shares at one dollar or more.
        price_step=Decimal("0.01"),
        takes_orders=False,
        same_day_selling=True,
        daily_band=False,
    )


MARKETS: Mapping[str, Market] = MappingProxyType(
    {
        market.code: market
        for market in (
            _indian("NSE", "National Stock Exchange of India"),
            _indian("BSE", "BSE (Bombay Stock Exchange)"),
        )
    }
)


US_MARKETS: Mapping[str, Market] = MappingProxyType(
    {
        market.code: market
        for market in (
            _american("NYSE", "New York Stock Exchange"),
            _american("NASDAQ", "Nasdaq Stock Market"),
        )
    }
)
"""Not in ``MARKETS``, since they are closed by default. ``open_markets`` has them when open."""


def open_markets() -> Mapping[str, Market]:
    """The markets this installation has open: the Indian ones, and the US ones when set."""
    return {**MARKETS, **US_MARKETS} if us_market_open() else MARKETS


def get_market(code: str) -> Market:
    try:
        return open_markets()[code]
    except KeyError:
        raise ValueError(f"There is no market with the code {code!r}.") from None


def market_of(instrument_id: str) -> Market:
    """The market of an instrument, such as ``NSE:RELIANCE``."""
    return get_market(InstrumentId(instrument_id).exchange)


def market_abroad(symbol: str) -> Market | None:
    """The market of a share outside India, by the symbol that prices and accounts go by. None for
    an Indian one.

    The same while that market is closed, so that an account can always tell what it holds.
    """
    return US_MARKETS.get(symbol.partition(":")[0])


def currency_of(symbol: str) -> str:
    """What a share is paid in, also while its market is closed."""
    market = market_abroad(symbol)
    return RUPEES if market is None else market.currency


CURRENCIES = tuple(dict.fromkeys(m.currency for m in (*MARKETS.values(), *US_MARKETS.values())))
"""What a practice account can hold. Rupees are first."""


__all__ = [
    "CURRENCIES",
    "MARKETS",
    "US_MARKETS",
    "Market",
    "currency_of",
    "get_market",
    "market_abroad",
    "market_of",
    "open_markets",
]
