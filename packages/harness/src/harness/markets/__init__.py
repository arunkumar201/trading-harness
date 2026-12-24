"""What a market is: its currency, hours, time zone and settlement. Ask here, don't assume India.

Trading days and holidays stay in :mod:`harness.calendar`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import time
from types import MappingProxyType
from zoneinfo import ZoneInfo

from harness.domain import InstrumentId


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


MARKETS: Mapping[str, Market] = MappingProxyType(
    {
        market.code: market
        for market in (
            _indian("NSE", "National Stock Exchange of India"),
            _indian("BSE", "BSE (Bombay Stock Exchange)"),
        )
    }
)


def get_market(code: str) -> Market:
    try:
        return MARKETS[code]
    except KeyError:
        raise ValueError(f"There is no market with the code {code!r}.") from None


def market_of(instrument_id: str) -> Market:
    """The market of an instrument, such as ``NSE:RELIANCE``."""
    return get_market(InstrumentId(instrument_id).exchange)


__all__ = ["MARKETS", "Market", "get_market", "market_of"]
