"""The connector library: brokers a person can connect to see what they hold.

A connector is a :class:`Broker`: one login and one ``portfolio`` in any market and currency. Add it
in its own module here, list it in ``all_brokers`` or ``real_connectors``, and check it with
:func:`harness.brokers.testing.assert_broker_contract`. The app's chat, goals and MCP server then
have it, with nothing else to change. See ``docs/brokers.md``.

A ``Broker`` only reads: it has no way to place, change or cancel an order, and its connection to
the broker refuses every address that could. Orders are a separate thing,
:mod:`harness.brokers.trading`, that only the API's order service is given.

Amounts stay in the currency they are in. Nothing is converted or added across currencies, because
the app has no licensed exchange rates.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Literal, Protocol

from pydantic import BaseModel, SecretStr

from harness.calendar import IST
from harness.market import MarketDataProvider

if TYPE_CHECKING:
    import httpx

    from harness.brokers.trading import Trader

_LOGIN_ENDS = time(6, 0)  # Indian brokers end each API login in the early morning.

AssetType = Literal["equity", "etf", "currency_future"]


Keys = Mapping[str, str]
"""What the person copied from their broker, by the names in :attr:`Broker.keys`."""


class KeyField(BaseModel):
    """One thing to copy from the broker's own site."""

    name: str
    label: str
    secret: bool = True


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
    last_price: Decimal | None = None
    """None, as are ``value`` and ``profit``, when the broker gives no price with its holdings."""
    value: Decimal | None = None
    profit: Decimal | None = None


class Cash(BaseModel):
    currency: str
    amount: Decimal


class Portfolio(BaseModel):
    holdings: list[Holding]
    cash: list[Cash]
    as_of: date
    positions: list[Holding] = []
    """Today's open positions, where the broker keeps them apart from holdings."""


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
    demo: bool
    """The broker's own demo or paper account: no real money."""
    keys: tuple[KeyField, ...]
    """What the person gives before they can log in. Empty for a practice broker."""

    def login_url(self, state: str, keys: Keys) -> str | None:
        """The broker's own login page, or None when it has no such step."""
        ...

    async def exchange(self, code: str, keys: Keys) -> BrokerSession:
        """Turn the keys, and what a login sent back, into a session. The token may hold more than
        the broker's own token, as long as it is all this connector needs to read."""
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


def real_connectors(
    client: httpx.AsyncClient, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
) -> tuple[list[Broker], list[Trader]]:
    """Real brokers and their demo accounts, India first: what reads, and apart from it what can
    place orders. ``docs/brokers.md`` says what each needs."""
    from harness.brokers import alpaca, dhan, groww, upstox, zerodha

    brokers: list[Broker] = []
    traders: list[Trader] = []
    for module in (zerodha, groww, upstox, dhan, alpaca):
        reading, placing = module.connectors(client, clock)
        brokers.extend(reading)
        traders.extend(placing)
    return brokers, traders
