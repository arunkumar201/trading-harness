"""Alpaca: US shares and ETFs, on its paper account and on a live one.

Both share one API and differ only in host and keys. The person pastes a key pair, so there is no
login page, and the keys work until the person deletes them at Alpaca.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Literal
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, Field, SecretStr, TypeAdapter, ValidationError

from harness.brokers import Broker, BrokerSession, Cash, Holding, KeyField, Keys, Portfolio
from harness.brokers.errors import BrokerError, LoginEnded, OutcomeUnknown, Rejected
from harness.brokers.trading import BrokerOrder, Exchange, LiveOrder, Status, Trader
from harness.brokers.wire import Wire, said

_PAPER = "https://paper-api.alpaca.markets"
_LIVE = "https://api.alpaca.markets"
_KEYS_LAST = timedelta(days=365)
_NEW_YORK = ZoneInfo("America/New_York")
_KEY = re.compile(r"[!-9;-~]+")  # printable, with no space and no colon: a colon joins the pair
_MOST_ORDERS = "500"

_SHOWS = " Shows US shares and ETFs only, not options or crypto."
_PAPER_NOTICE = "Alpaca's own demo account, with no real money. Use the keys of a paper account."
_LIVE_NOTICE = (
    "A real account with real money. Whether a resident of India may open a live account is for "
    "Alpaca to confirm. Under India's Liberalised Remittance Scheme (LRS), only shares bought with "
    "your own cash are allowed: no borrowing (margin) and no short selling."
)


class _Account(BaseModel):
    id: str = Field(min_length=1)
    account_number: str | None = None
    currency: Literal["USD"] = "USD"
    cash: Decimal


class _Position(BaseModel):
    symbol: str = Field(min_length=1)
    exchange: str = ""
    asset_class: str
    side: Literal["long", "short"]
    qty: Decimal
    avg_entry_price: Decimal
    current_price: Decimal | None = None
    market_value: Decimal | None = None
    unrealized_pl: Decimal | None = None


class _Order(BaseModel):
    """Also orders made elsewhere, such as for an amount of money, which have no ``qty``."""

    id: str = Field(min_length=1)
    client_order_id: str | None = None
    symbol: str | None = None
    asset_class: str | None = None
    side: str | None = None
    qty: Decimal | None = None
    filled_qty: Decimal = Decimal(0)
    limit_price: Decimal | None = None
    status: str


_ACCOUNT = TypeAdapter(_Account)
_POSITIONS = TypeAdapter(list[_Position])
_ORDER = TypeAdapter(_Order)
_ORDERS = TypeAdapter(list[_Order])

_STATUS: dict[str, Status] = {
    **dict.fromkeys(
        [
            "new",
            "accepted",
            "pending_new",
            "accepted_for_bidding",
            "pending_review",
            "held",
            "partially_filled",
            "done_for_day",
            "pending_cancel",
            "pending_replace",
            "stopped",
            "suspended",
            "calculated",
        ],
        "open",
    ),
    "filled": "filled",
    "canceled": "cancelled",
    "expired": "cancelled",
    "replaced": "cancelled",
    "rejected": "rejected",
}


class _NoSuchOrder(Rejected):
    pass


class _SameId(Rejected):
    """Alpaca already has an order with this client order id."""


def _error(status: int, data: Any) -> BrokerError | None:
    """Alpaca's own errors are ``{"code": 40310000, "message": "..."}``."""
    body = data if isinstance(data, dict) else {}
    message = said(body.get("message"))
    if status == 401:
        return LoginEnded(
            "Alpaca doesn't take these keys. Copy both again: paper and live accounts have "
            "different ones."
        )
    if status == 404 and "code" in body:
        return _NoSuchOrder("Alpaca has no such order.")
    if status == 422 and "client_order_id" in message and "unique" in message:
        return _SameId("Alpaca already has an order with this id.")
    # A 403 with no code is about the keys. With one it is about the order, such as too little cash.
    if status in (400, 422) or (status == 403 and "code" in body):
        return Rejected(f"Alpaca refused this: {message}" if message else "Alpaca refused this.")
    return None


def _parse[T](shape: TypeAdapter[T], data: Any) -> T:
    try:
        return shape.validate_python(data)
    except ValidationError:
        # Not chained: the error quotes the answer, which holds the person's account.
        raise BrokerError("Alpaca sent an answer that can't be read.") from None


def _headers(token: str) -> dict[str, str]:
    key, _, secret = token.partition(":")
    if not (_KEY.fullmatch(key) and _KEY.fullmatch(secret)):
        raise LoginEnded("Alpaca needs both the key ID and the secret key. Connect again.")
    return {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}


class AlpacaBroker:
    """Reads one kind of Alpaca account. Its token is the key pair."""

    sample = False
    markets: tuple[str, ...] = ("US",)
    currencies: tuple[str, ...] = ("USD",)
    keys: tuple[KeyField, ...] = (
        KeyField(name="api_key", label="API key ID", secret=False),
        KeyField(name="api_secret", label="API secret key"),
    )

    def __init__(
        self, client: httpx.AsyncClient, clock: Callable[[], datetime], *, demo: bool
    ) -> None:
        self.id = "alpaca-paper" if demo else "alpaca"
        self.title = "Alpaca paper account (demo)" if demo else "Alpaca"
        self.notice = (_PAPER_NOTICE if demo else _LIVE_NOTICE) + _SHOWS
        self.demo = demo
        self._clock = clock
        self._wire = Wire(
            "Alpaca",
            _PAPER if demo else _LIVE,
            ("GET /v2/account", "GET /v2/positions"),
            client,
            error=_error,
        )

    def login_url(self, state: str, keys: Keys) -> str | None:
        return None

    async def exchange(self, code: str, keys: Keys) -> BrokerSession:
        token = ":".join(keys.get(field.name, "").strip() for field in self.keys)
        account = await self._account(token)
        return BrokerSession(
            token=SecretStr(token),
            account_label=f"Account ending {(account.account_number or account.id)[-4:]}",
            expires_at=self._clock() + _KEYS_LAST,
        )

    async def portfolio(self, token: str) -> Portfolio:
        account, positions = await asyncio.gather(
            self._account(token),
            self._wire.request("GET", "/v2/positions", headers=_headers(token)),
        )
        return Portfolio(
            holdings=[
                _holding(position)
                for position in _parse(_POSITIONS, positions)
                if position.asset_class == "us_equity"
            ],
            # Never buying_power, which counts money Alpaca would lend.
            cash=[Cash(currency=account.currency, amount=account.cash)],
            as_of=self._clock().astimezone(_NEW_YORK).date(),
        )

    async def logout(self, token: str) -> None:
        """Nothing to end: only the person can delete the keys, at Alpaca."""

    async def _account(self, token: str) -> _Account:
        data = await self._wire.request("GET", "/v2/account", headers=_headers(token))
        return _parse(_ACCOUNT, data)


def _holding(position: _Position) -> Holding:
    return Holding(
        symbol=position.symbol,
        market=position.exchange or "US",
        asset_type="equity",  # Alpaca doesn't say here which of them are ETFs.
        currency="USD",
        quantity=-abs(position.qty) if position.side == "short" else position.qty,
        multiplier=1,
        average_price=position.avg_entry_price,
        last_price=position.current_price,
        value=position.market_value,
        profit=position.unrealized_pl,
    )


class AlpacaTrader:
    """Limit orders for the day, in whole US shares, on one kind of Alpaca account."""

    exchanges: tuple[Exchange, ...] = ("US",)

    def __init__(self, client: httpx.AsyncClient, *, demo: bool) -> None:
        self.id = "alpaca-paper" if demo else "alpaca"
        self.demo = demo
        self._wire = Wire(
            "Alpaca",
            _PAPER if demo else _LIVE,
            (
                "POST /v2/orders",
                "DELETE /v2/orders/{id}",
                "GET /v2/orders",
                "GET /v2/orders:by_client_order_id",
            ),
            client,
            error=_error,
        )

    async def place(self, token: str, order: LiveOrder) -> str:
        if order.exchange not in self.exchanges:
            raise Rejected("Alpaca only takes orders for US shares.")
        body = {
            "symbol": order.symbol,
            "side": order.side.lower(),
            "type": "limit",
            "time_in_force": "day",
            "qty": str(order.quantity),
            "limit_price": f"{order.price:f}",
            "client_order_id": order.client_order_id,
        }
        try:
            data = await self._wire.request(
                "POST", "/v2/orders", headers=_headers(token), body=body
            )
        except _SameId:
            return await self._already_sent(token, order)
        try:
            return _parse(_ORDER, data).id
        except BrokerError:
            raise OutcomeUnknown(
                "Alpaca took this order but sent an answer that can't be read."
            ) from None

    async def _already_sent(self, token: str, order: LiveOrder) -> str:
        """The id of the order that Alpaca already has under this client order id."""
        try:
            found = await self.find(token, order.client_order_id)
        except BrokerError:
            found = None
        if found is None:
            raise OutcomeUnknown(
                "Alpaca says it already has an order with this id, but it can't be looked up now."
            )
        if (found.symbol, found.side, found.quantity, found.price) != (
            order.symbol,
            order.side,
            order.quantity,
            order.price,
        ):
            raise Rejected("Alpaca already has a different order with this id. Nothing was sent.")
        return found.order_id

    async def cancel(self, token: str, order_id: str) -> None:
        await self._wire.request("DELETE", f"/v2/orders/{order_id}", headers=_headers(token))

    async def orders(self, token: str) -> list[BrokerOrder]:
        """The newest 500. Orders made elsewhere that aren't for whole US shares are left out."""
        data = await self._wire.request(
            "GET",
            "/v2/orders",
            headers=_headers(token),
            params={"status": "all", "limit": _MOST_ORDERS, "direction": "desc"},
        )
        found = (_broker_order(order) for order in _parse(_ORDERS, data))
        return [order for order in found if order is not None]

    async def find(self, token: str, client_order_id: str) -> BrokerOrder | None:
        try:
            data = await self._wire.request(
                "GET",
                "/v2/orders:by_client_order_id",
                headers=_headers(token),
                params={"client_order_id": client_order_id},
            )
        except _NoSuchOrder:
            return None
        order = _broker_order(_parse(_ORDER, data))
        if order is None or order.client_order_id != client_order_id:
            raise BrokerError("Alpaca sent an answer that can't be read.")
        return order


def _broker_order(order: _Order) -> BrokerOrder | None:
    """None for an order that isn't for whole US shares."""
    if (
        order.asset_class != "us_equity"
        or not order.symbol
        or order.side not in ("buy", "sell")
        or order.qty is None
        or order.qty % 1
        or order.filled_qty % 1
    ):
        return None
    return BrokerOrder(
        order_id=order.id,
        client_order_id=order.client_order_id,
        symbol=order.symbol,
        side="BUY" if order.side == "buy" else "SELL",
        quantity=int(order.qty),
        filled_quantity=int(order.filled_qty),
        price=order.limit_price,
        status=_STATUS.get(order.status, "unknown"),
        broker_status=said(order.status),
    )


def connectors(
    client: httpx.AsyncClient, clock: Callable[[], datetime]
) -> tuple[list[Broker], list[Trader]]:
    """The paper account first, then the live one."""
    return (
        [AlpacaBroker(client, clock, demo=demo) for demo in (True, False)],
        [AlpacaTrader(client, demo=demo) for demo in (True, False)],
    )
