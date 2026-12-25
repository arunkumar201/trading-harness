"""Practice brokers: made-up accounts inside this app, to try the connect flow with no keys."""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from pydantic import SecretStr

from harness.brokers import (
    AssetType,
    Broker,
    BrokerSession,
    Cash,
    Holding,
    KeyField,
    Keys,
    Portfolio,
    next_login_end,
)
from harness.market import MarketDataProvider
from harness.tools import ToolError

_HOLDINGS = 5
_HELD_SINCE_DAYS = 90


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
    demo: bool = True
    keys: tuple[KeyField, ...] = ()

    def login_url(self, state: str, keys: Keys) -> str | None:
        return None

    async def exchange(self, code: str, keys: Keys) -> BrokerSession:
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
