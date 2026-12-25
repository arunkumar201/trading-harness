"""Stand-ins for a real broker: what it holds, what it does with an order, and what it was sent."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
from harness.brokers import (
    AssetType,
    Broker,
    BrokerSession,
    Cash,
    Holding,
    KeyField,
    Keys,
    Portfolio,
)
from harness.brokers.trading import BrokerOrder, Exchange, LiveOrder, Trader
from pydantic import SecretStr

Connectors = Callable[
    [httpx.AsyncClient, Callable[[], datetime]], tuple[list[Broker], list[Trader]]
]
SECRETS = {"api_key": "KEY-nobody-may-see", "api_secret": "SECRET-nobody-may-see"}
TOKEN = "TOKEN-nobody-may-see"
ACCOUNT = "ACCOUNT-4711"


def holding(
    symbol: str, quantity: str, currency: str = "USD", kind: AssetType = "equity"
) -> Holding:
    return Holding(
        symbol=symbol,
        market="NASDAQ" if currency == "USD" else "NSE",
        asset_type=kind,
        currency=currency,
        quantity=Decimal(quantity),
        multiplier=1,
        average_price=Decimal(10),
    )


@dataclass
class FakeBroker:
    """The account behind it is shared with its ``FakeTrader``."""

    id: str
    demo: bool = True
    currencies: tuple[str, ...] = ("USD",)
    holdings: list[Holding] = field(default_factory=list)
    positions: list[Holding] = field(default_factory=list)
    cash: list[Cash] = field(default_factory=list)
    seconds: float = 0
    failure: Exception | None = None
    logged_out: list[str] = field(default_factory=list)
    logins: list[dict[str, str]] = field(default_factory=list)
    sample: bool = False
    markets: tuple[str, ...] = ("US",)
    notice: str = "A stand-in."
    keys: tuple[KeyField, ...] = (
        KeyField(name="api_key", label="API key", secret=False),
        KeyField(name="api_secret", label="API secret"),
    )

    @property
    def title(self) -> str:
        return f"Fake {self.id}"

    def login_url(self, state: str, keys: Keys) -> str | None:
        return f"https://{self.id}.test/login?state={state}" if self.id == "zerodha" else None

    async def exchange(self, code: str, keys: Keys) -> BrokerSession:
        self.logins.append({"code": code, **keys})
        return BrokerSession(
            token=SecretStr(TOKEN),
            account_label=ACCOUNT,
            expires_at=datetime.now(UTC) + timedelta(days=365),
        )

    async def portfolio(self, token: str) -> Portfolio:
        assert token == TOKEN
        await asyncio.sleep(self.seconds)
        if self.failure is not None:
            raise self.failure
        return Portfolio(
            holdings=self.holdings,
            positions=self.positions,
            cash=self.cash,
            as_of=date(2026, 12, 18),
        )

    async def logout(self, token: str) -> None:
        self.logged_out.append(token)


@dataclass
class FakeTrader:
    id: str
    demo: bool = True
    exchanges: tuple[Exchange, ...] = ("US",)
    placed: list[LiveOrder] = field(default_factory=list)
    book: dict[str, BrokerOrder] = field(default_factory=dict)
    cancelled: list[str] = field(default_factory=list)
    failure: BaseException | None = None
    """What ``place`` raises instead of an order id."""
    took_it: bool = False
    """Whether the broker has the order all the same."""
    seconds: float = 0
    cancel_failure: Exception | None = None
    list_failure: Exception | None = None

    async def place(self, token: str, order: LiveOrder) -> str:
        assert token == TOKEN
        self.placed.append(order)
        await asyncio.sleep(self.seconds)
        if self.failure is None or self.took_it:
            self.add(order.symbol, order.side, order.quantity, order.price, order.client_order_id)
        if self.failure is not None:
            raise self.failure
        return f"b-{order.client_order_id}"

    def add(self, symbol: str, side: Any, quantity: int, price: Decimal | None, ours: str) -> None:
        self.book[ours] = BrokerOrder(
            order_id=f"b-{ours}",
            client_order_id=ours,
            symbol=symbol,
            side=side,
            quantity=quantity,
            price=price,
            status="open",
            broker_status="accepted",
        )

    def change(self, ours: str, **values: Any) -> None:
        self.book[ours] = self.book[ours].model_copy(update=values)

    async def cancel(self, token: str, order_id: str) -> None:
        self.cancelled.append(order_id)
        if self.cancel_failure is not None:
            raise self.cancel_failure
        self.change(order_id.removeprefix("b-"), status="cancelled")

    async def orders(self, token: str) -> list[BrokerOrder]:
        if self.list_failure is not None:
            raise self.list_failure
        return list(self.book.values())

    async def find(self, token: str, client_order_id: str) -> BrokerOrder | None:
        return self.book.get(client_order_id)


@dataclass
class Fakes:
    """A demo account for US shares and a real one for Indian shares."""

    paper: FakeBroker = field(
        default_factory=lambda: FakeBroker(
            "alpaca-paper",
            holdings=[holding("AAPL", "10")],
            cash=[Cash(currency="USD", amount=Decimal(1500))],
        )
    )
    paper_trader: FakeTrader = field(default_factory=lambda: FakeTrader("alpaca-paper"))
    real: FakeBroker = field(
        default_factory=lambda: FakeBroker(
            "zerodha",
            demo=False,
            currencies=("INR",),
            markets=("NSE", "BSE"),
            holdings=[holding("INFY", "10", "INR")],
            cash=[Cash(currency="INR", amount=Decimal(1_000_000))],
        )
    )
    real_trader: FakeTrader = field(
        default_factory=lambda: FakeTrader("zerodha", demo=False, exchanges=("NSE", "BSE"))
    )

    def __call__(
        self, client: httpx.AsyncClient, clock: Callable[[], datetime]
    ) -> tuple[list[Broker], list[Trader]]:
        return [self.real, self.paper], [self.real_trader, self.paper_trader]
