"""Brokers a person can connect to see what they hold, in any market and currency. Reading only.

There is deliberately no way here to place, change or cancel an order. The only brokers are practice
ones that run inside this app, so nothing here reaches a real one. A real connector is another
:class:`Broker`, and waits for the owner to change the money rules in ``docs/standards.md``.

Amounts stay in the currency they are in. Nothing is converted or added across currencies, because
the app has no licensed exchange rates.
"""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Literal, Protocol

from pydantic import BaseModel, SecretStr

from harness.calendar import IST
from harness.market import MarketDataProvider
from harness.tools import ToolError

_LOGIN_ENDS = time(6, 0)  # Indian brokers end each API login in the early morning.
_HOLDINGS = 5
_HELD_SINCE_DAYS = 90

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


@dataclass(kw_only=True)
class PracticeBroker:
    """A pretend broker with the same made-up account for everyone."""

    id: str
    title: str
    markets: tuple[str, ...]
    currencies: tuple[str, ...]
    notice: str
    account: Callable[[], Portfolio]
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    sample: bool = True

    def login_url(self, state: str) -> str | None:
        return None

    async def exchange(self, code: str) -> BrokerSession:
        if code != "practice":
            raise ToolError("The practice login didn't finish. Start again.")
        return BrokerSession(
            token=SecretStr(f"practice-{secrets.token_urlsafe(24)}"),
            account_label="PRACTICE",
            expires_at=next_login_end(self.clock()),
        )

    async def portfolio(self, token: str) -> Portfolio:
        return await asyncio.to_thread(self.account)

    async def logout(self, token: str) -> None:
        return None


_PRETEND = "A pretend broker inside this app, to try how connecting works. "
_READS_ONLY = " It reads only and cannot place orders."


def practice_brokers(
    provider: MarketDataProvider, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
) -> list[Broker]:
    """One for each kind of account the app can show: India, abroad and currencies."""
    return [
        PracticeBroker(
            id="practice",
            title="Practice broker (India)",
            markets=("NSE",),
            currencies=("INR",),
            notice=_PRETEND + "Made-up holdings at this app's prices." + _READS_ONLY,
            account=lambda: _indian_shares(provider),
            clock=clock,
        ),
        PracticeBroker(
            id="practice-global",
            title="Practice broker (US shares)",
            markets=("NASDAQ", "NYSE Arca"),
            currencies=("USD",),
            notice=_PRETEND
            + "Made-up holdings and prices. From India, money goes abroad only under the "
            "Liberalised Remittance Scheme, which bars margin and derivatives." + _READS_ONLY,
            account=lambda: _made_up(provider.last_session(), _US, {"USD": "1200.00"}),
            clock=clock,
        ),
        PracticeBroker(
            id="practice-currency",
            title="Practice broker (currencies)",
            markets=("NSE currency derivatives",),
            currencies=("INR", "USD"),
            notice=_PRETEND
            + "Made-up currency futures and rates. Residents of India may trade foreign exchange "
            "only on NSE, BSE, MSE or a platform that the RBI authorised." + _READS_ONLY,
            account=lambda: _made_up(
                provider.last_session(), _CURRENCIES, {"INR": "50000.00", "USD": "0.00"}
            ),
            clock=clock,
        ),
    ]


# symbol, market, asset type, currency, quantity, multiplier, bought at, now
_Row = tuple[str, str, AssetType, str, int, int, str, str]
_US: tuple[_Row, ...] = (
    ("AAPL", "NASDAQ", "equity", "USD", 12, 1, "180.00", "192.40"),
    ("MSFT", "NASDAQ", "equity", "USD", 5, 1, "410.00", "398.25"),
    ("VOO", "NYSE Arca", "etf", "USD", 3, 1, "480.00", "512.10"),
)
_CURRENCIES: tuple[_Row, ...] = (
    ("USDINR", "NSE", "currency_future", "INR", 2, 1000, "84.2500", "84.9000"),
    ("EURINR", "NSE", "currency_future", "INR", -1, 1000, "92.1000", "91.6500"),
    ("EURUSD", "NSE", "currency_future", "USD", 1, 1000, "1.0850", "1.0790"),
)


def _holding(row: _Row) -> Holding:
    symbol, market, asset_type, currency, quantity, multiplier, bought, now = row
    units, average, last = Decimal(quantity * multiplier), Decimal(bought), Decimal(now)
    cent = Decimal("0.01")
    return Holding(
        symbol=symbol,
        market=market,
        asset_type=asset_type,
        currency=currency,
        quantity=Decimal(quantity),
        multiplier=multiplier,
        average_price=average,
        last_price=last,
        value=(last * units).quantize(cent),
        profit=((last - average) * units).quantize(cent),
    )


def _made_up(as_of: date, rows: tuple[_Row, ...], cash: dict[str, str]) -> Portfolio:
    return Portfolio(
        holdings=[_holding(row) for row in rows],
        cash=[Cash(currency=c, amount=Decimal(amount)) for c, amount in cash.items()],
        as_of=as_of,
    )


def _indian_shares(provider: MarketDataProvider) -> Portfolio:
    last = provider.last_session()
    rows: list[_Row] = []
    for instrument in provider.instruments():
        bars, _ = provider.bars(instrument.symbol, last - timedelta(days=_HELD_SINCE_DAYS), last)
        if not bars:
            continue
        bought, now = (f"{bar.close:.2f}" for bar in (bars[0], bars[-1]))
        quantity = 10 * (len(rows) + 1)
        rows.append((instrument.symbol, "NSE", "equity", "INR", quantity, 1, bought, now))
        if len(rows) == _HOLDINGS:
            break
    return _made_up(last, tuple(rows), {"INR": "25000.00"})
