"""The connector library: brokers a person can connect to see what they hold. Reading only.

A connector is a :class:`Broker`: one login and one ``portfolio`` in any market and currency. Add it
in its own module here, list it in ``all_brokers``, and check it with
:func:`harness.brokers.testing.assert_broker_contract`. The app's screen, the chat, the goals and
the MCP server then have it, with nothing else to change. See ``docs/brokers.md``.

There is deliberately no way here to place, change or cancel an order. The only brokers are practice
ones that run inside this app, so nothing here reaches a real one. A real connector waits for the
owner to change the money rules in ``docs/standards.md``.

Amounts stay in the currency they are in. Nothing is converted or added across currencies, because
the app has no licensed exchange rates.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal, Protocol

from pydantic import BaseModel, SecretStr

from harness.calendar import IST
from harness.market import MarketDataProvider

_LOGIN_ENDS = time(6, 0)  # Indian brokers end each API login in the early morning.

AssetType = Literal["equity", "etf", "currency_future"]


class BrokerSession(BaseModel):
    """What a finished login gives. The token never leaves the server."""

    token: SecretStr
    account_label: str
    expires_at: datetime


class Holding(BaseModel):
    symbol: str
    market: str
    asset_type: AssetType
    currency: str
    """Of ``average_price``, ``last_price``, ``value`` and ``profit``."""
    quantity: Decimal
    """Below zero for a short position."""
    multiplier: int
    """Units in one of ``quantity``: 1 for a share, the lot size of a future."""
    average_price: Decimal
    last_price: Decimal
    value: Decimal
    profit: Decimal


class Cash(BaseModel):
    currency: str
    amount: Decimal


class Portfolio(BaseModel):
    holdings: list[Holding]
    cash: list[Cash]
    as_of: date


class Broker(Protocol):
    """One broker. Give it no method that changes anything in the person's account."""

    id: str
    title: str
    sample: bool
    """Made up inside this app: no real account, and its token opens nothing."""
    markets: tuple[str, ...]
    currencies: tuple[str, ...]
    notice: str
    """What a person reads before they connect, with any limit of the law."""

    def login_url(self, state: str) -> str | None:
        """The broker's own login page, or None when the app shows the login itself."""
        ...

    async def exchange(self, code: str) -> BrokerSession:
        """Turn what the login sent back into a session."""
        ...

    async def portfolio(self, token: str) -> Portfolio: ...

    async def logout(self, token: str) -> None: ...


def next_login_end(now: datetime) -> datetime:
    """The first 06:00 India time after ``now``."""
    local = now.astimezone(IST)
    end = datetime.combine(local.date(), _LOGIN_ENDS, IST)
    return (end if end > local else end + timedelta(days=1)).astimezone(UTC)


def all_brokers(
    provider: MarketDataProvider, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
) -> list[Broker]:
    """Every connector the app offers, India first."""
    from harness.brokers.practice import practice_brokers

    return practice_brokers(provider, clock)
