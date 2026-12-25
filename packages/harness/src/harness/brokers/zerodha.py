"""Zerodha, through Kite Connect v3: one class that reads and, apart from it, one that orders."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from urllib.parse import urlencode

import httpx
from pydantic import BaseModel, Field, SecretStr, ValidationError

from harness.brokers import (
    Broker,
    BrokerSession,
    Cash,
    Holding,
    KeyField,
    Keys,
    Portfolio,
    next_login_end,
)
from harness.brokers.errors import BrokerError, LoginEnded, OutcomeUnknown, Rejected
from harness.brokers.trading import BrokerOrder, Exchange, LiveOrder, Status, Trader
from harness.brokers.wire import Wire, said
from harness.calendar import IST
from harness.orders import Side

_API = "https://api.kite.trade"
_LOGIN = "https://kite.zerodha.com/connect/login"
_VERSION = {"X-Kite-Version": "3"}
_READS = (
    "POST /session/token",
    "DELETE /session/token",
    "GET /portfolio/holdings",
    "GET /portfolio/positions",
    "GET /user/margins",
)
_ORDERS = ("POST /orders/regular", "DELETE /orders/regular/{order_id}", "GET /orders")

_SAID_NO = {"InputException", "MarginException", "HoldingException", "PermissionException"}
_SAID_NO_BELOW_500 = {"OrderException", "UserException"}  # with a 5xx the order may have gone in

_OPEN = {
    "OPEN",
    "PUT ORDER REQ RECEIVED",
    "VALIDATION PENDING",
    "OPEN PENDING",
    "MODIFY VALIDATION PENDING",
    "MODIFY PENDING",
    "TRIGGER PENDING",
    "CANCEL PENDING",
    "AMO REQ RECEIVED",
}
_ENDED: dict[str, Status] = {
    "COMPLETE": "filled",
    "CANCELLED": "cancelled",
    "REJECTED": "rejected",
}


class _Answer[T](BaseModel):
    status: Literal["success"]
    data: T


class _Login(BaseModel):
    user_id: str = Field(min_length=1)
    access_token: str = Field(min_length=1)


class _Held(BaseModel):
    tradingsymbol: str
    exchange: str
    quantity: Decimal
    average_price: Decimal
    last_price: Decimal
    pnl: Decimal


class _HeldShares(_Held):
    t1_quantity: Decimal


class _Position(_Held):
    multiplier: int


class _Positions(BaseModel):
    net: list[_Position]


class _Available(BaseModel):
    cash: Decimal


class _Segment(BaseModel):
    available: _Available


class _Margins(BaseModel):
    equity: _Segment


class _Placed(BaseModel):
    order_id: str = Field(min_length=1)


class _Order(BaseModel):
    order_id: str
    status: str
    tradingsymbol: str
    transaction_type: Side
    quantity: int
    filled_quantity: int
    price: Decimal | None
    tag: str | None = None
    tags: list[str] | None = None


def _read[M: BaseModel](kind: type[M], answer: Any) -> M:
    try:
        return kind.model_validate(answer)
    except ValidationError:
        # Not chained: a validation error prints what it was given, which may be a token.
        raise BrokerError("Zerodha sent an answer that can't be read.") from None


def _error(status: int, body: Any) -> BrokerError | None:
    if not isinstance(body, dict):
        return None
    kind, words = body.get("error_type"), said(body.get("message"))
    if kind == "TokenException":
        return LoginEnded(f"Your Zerodha login has ended. Connect again. {words}".strip())
    if kind in _SAID_NO or (kind in _SAID_NO_BELOW_500 and status < 500):
        return Rejected(f"Zerodha refused this. {words}".strip())
    return None


def _headers(token: str) -> dict[str, str]:
    return {**_VERSION, "Authorization": f"token {token}"}


def _key(keys: Keys, name: str) -> str:
    value = keys.get(name, "").strip()
    if not (value.isascii() and value.isalnum()):
        raise BrokerError("Give the API key and API secret as your Kite developer app shows them.")
    return value


class Zerodha:
    """Reads one person's account. The session token is ``api_key:access_token``."""

    id = "zerodha"
    title = "Zerodha"
    sample = False
    demo = False
    markets: tuple[str, ...] = ("NSE", "BSE")
    currencies: tuple[str, ...] = ("INR",)
    notice = (
        "This is your real Zerodha account. It reads your holdings, today's share positions and "
        "your cash. Futures, options and commodities aren't shown. You need your own API key and "
        "secret from Zerodha's Kite Connect site, and you log in with Zerodha again each day, "
        "because each login ends at 6 in the morning. Zerodha's terms limit sharing API keys with "
        "third parties, so you may need its written approval first."
    )
    keys: tuple[KeyField, ...] = (
        KeyField(name="api_key", label="API key", secret=False),
        KeyField(name="api_secret", label="API secret"),
    )

    def __init__(self, client: httpx.AsyncClient, clock: Callable[[], datetime]) -> None:
        self._wire = Wire("Zerodha", _API, _READS, client, error=_error)
        self._clock = clock

    def login_url(self, state: str, keys: Keys) -> str | None:
        query = {
            "v": "3",
            "api_key": _key(keys, "api_key"),
            "redirect_params": urlencode({"state": state}),
        }
        return f"{_LOGIN}?{urlencode(query)}"

    async def exchange(self, code: str, keys: Keys) -> BrokerSession:
        api_key, secret = _key(keys, "api_key"), _key(keys, "api_secret")
        if not code:
            raise BrokerError("The Zerodha login didn't finish. Start again.")
        answer = await self._wire.request(
            "POST",
            "/session/token",
            headers=_VERSION,
            form={
                "api_key": api_key,
                "request_token": code,
                "checksum": hashlib.sha256(f"{api_key}{code}{secret}".encode()).hexdigest(),
            },
            changes=False,
        )
        login = _read(_Answer[_Login], answer).data
        return BrokerSession(
            token=SecretStr(f"{api_key}:{login.access_token}"),
            account_label=login.user_id,
            expires_at=next_login_end(self._clock()),
        )

    async def portfolio(self, token: str) -> Portfolio:
        headers = _headers(token)
        held, positions, margins = await asyncio.gather(
            self._wire.request("GET", "/portfolio/holdings", headers=headers),
            self._wire.request("GET", "/portfolio/positions", headers=headers),
            self._wire.request("GET", "/user/margins", headers=headers),
        )
        return Portfolio(
            holdings=[
                # Shares bought yesterday are counted apart until they are settled.
                _holding(row, row.quantity + row.t1_quantity)
                for row in _read(_Answer[list[_HeldShares]], held).data
            ],
            positions=[
                _holding(row, row.quantity, row.multiplier)
                for row in _read(_Answer[_Positions], positions).data.net
                if row.quantity and row.exchange in self.markets
            ],
            cash=[
                Cash(
                    currency="INR",
                    amount=_read(_Answer[_Margins], margins).data.equity.available.cash,
                )
            ],
            as_of=self._clock().astimezone(IST).date(),
        )

    async def logout(self, token: str) -> None:
        api_key, _, access_token = token.partition(":")
        try:
            await self._wire.request(
                "DELETE",
                "/session/token",
                headers=_VERSION,
                params={"api_key": api_key, "access_token": access_token},
                changes=False,
            )
        except LoginEnded:
            return  # It is over already.


def _holding(row: _Held, quantity: Decimal, multiplier: int = 1) -> Holding:
    return Holding(
        symbol=row.tradingsymbol,
        market=row.exchange,
        asset_type="equity",  # Kite doesn't tell a fund from a share here.
        currency="INR",
        quantity=quantity,
        multiplier=multiplier,
        average_price=row.average_price,
        last_price=row.last_price,
        value=row.last_price * quantity * multiplier,
        profit=row.pnl,
    )


class ZerodhaTrader:
    """Limit orders for delivery. Kite has no guard against a double, so a lost answer is looked up
    by its tag and never sent again."""

    id = "zerodha"
    demo = False
    exchanges: tuple[Exchange, ...] = ("NSE", "BSE")

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._wire = Wire("Zerodha", _API, _ORDERS, client, error=_error)

    async def place(self, token: str, order: LiveOrder) -> str:
        if order.exchange not in self.exchanges:
            raise Rejected("Zerodha takes orders for NSE and BSE only.")
        answer = await self._wire.request(
            "POST",
            "/orders/regular",
            headers=_headers(token),
            form={
                "tradingsymbol": order.symbol,
                "exchange": order.exchange,
                "transaction_type": order.side,
                "order_type": "LIMIT",
                "quantity": str(order.quantity),
                "product": "CNC",
                "validity": "DAY",
                "price": f"{order.price:f}",
                "tag": order.client_order_id,
            },
        )
        return _changed(answer).order_id

    async def cancel(self, token: str, order_id: str) -> None:
        _changed(
            await self._wire.request(
                "DELETE", f"/orders/regular/{order_id}", headers=_headers(token)
            )
        )

    async def orders(self, token: str) -> list[BrokerOrder]:
        return [_order(row) for row in await self._book(token)]

    async def find(self, token: str, client_order_id: str) -> BrokerOrder | None:
        for row in await self._book(token):
            if client_order_id in (row.tag, *(row.tags or ())):
                return _order(row).model_copy(update={"client_order_id": client_order_id})
        return None

    async def _book(self, token: str) -> list[_Order]:
        answer = await self._wire.request("GET", "/orders", headers=_headers(token))
        return _read(_Answer[list[_Order]], answer).data


def _changed(answer: Any) -> _Placed:
    try:
        return _read(_Answer[_Placed], answer).data
    except BrokerError as error:
        raise OutcomeUnknown(
            "Zerodha sent an answer that can't be read, so it isn't known whether it did this."
        ) from error


def _order(row: _Order) -> BrokerOrder:
    return BrokerOrder(
        order_id=row.order_id,
        client_order_id=row.tag,
        symbol=row.tradingsymbol,
        side=row.transaction_type,
        quantity=row.quantity,
        filled_quantity=row.filled_quantity,
        price=row.price or None,  # Kite sends 0 for an order with no price
        status="open" if row.status in _OPEN else _ENDED.get(row.status, "unknown"),
        broker_status=said(row.status),
    )


def connectors(
    client: httpx.AsyncClient, clock: Callable[[], datetime]
) -> tuple[list[Broker], list[Trader]]:
    return [Zerodha(client, clock)], [ZerodhaTrader(client)]
