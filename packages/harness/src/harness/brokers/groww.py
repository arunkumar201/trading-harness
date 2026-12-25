"""Groww, through its Trade API: one class that reads and, apart from it, one that orders."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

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

_API = "https://api.groww.in/v1"
_READS = (
    "POST /token/api/access",
    "GET /user/detail",
    "GET /holdings/user",
    "GET /positions/user",
    "GET /margins/detail/user",
)
_ORDERS = (
    "POST /order/create",
    "POST /order/cancel",
    "GET /order/list",
    "GET /order/detail/{order_id}",
    "GET /order/status/reference/{reference}",
)
_SHARES = {"segment": "CASH"}
_PAGE = 100
_MOST_PAGES = 50

_OPEN = {
    "OPEN",
    "NEW",
    "ACKED",
    "TRIGGER_PENDING",
    "APPROVED",
    "CANCELLATION_REQUESTED",
    "MODIFICATION_REQUESTED",
}
_ENDED: dict[str, Status] = {
    "EXECUTED": "filled",
    "DELIVERY_AWAITED": "filled",
    "COMPLETED": "filled",
    "CANCELLED": "cancelled",
    "REJECTED": "rejected",
    "FAILED": "rejected",
}


class _NotFound(Rejected):
    """Groww has no such thing."""


class _Answer[T](BaseModel):
    status: Literal["SUCCESS"]
    payload: T


class _Login(BaseModel):
    token: str = Field(min_length=1)


class _User(BaseModel):
    ucc: str = Field(min_length=1)


class _Held(BaseModel):
    trading_symbol: str
    quantity: Decimal
    average_price: Decimal


class _Holdings(BaseModel):
    holdings: list[_Held]


class _Position(BaseModel):
    trading_symbol: str
    exchange: str
    quantity: Decimal
    net_price: Decimal


class _Positions(BaseModel):
    positions: list[_Position]


class _Margins(BaseModel):
    clear_cash: Decimal


class _Change(BaseModel):
    groww_order_id: str = Field(min_length=1)
    order_status: str
    remark: str | None = None


class _Order(BaseModel):
    groww_order_id: str
    order_reference_id: str | None = None
    trading_symbol: str
    order_status: str
    quantity: int
    filled_quantity: int | None = None
    price: Decimal | None = None
    transaction_type: Side


class _Orders(BaseModel):
    order_list: list[_Order]


def _read[M: BaseModel](kind: type[M], answer: Any) -> M:
    try:
        return kind.model_validate(answer)
    except ValidationError:
        # Not chained: a validation error prints what it was given, which may be a token.
        raise BrokerError("Groww sent an answer that can't be read.") from None


def _said(body: Any) -> tuple[object, str]:
    """The code and the words of an error, both empty when there is none."""
    found = body.get("error") if isinstance(body, dict) else None
    return (found.get("code"), said(found.get("message"))) if isinstance(found, dict) else ("", "")


def _error(status: int, body: Any) -> BrokerError | None:
    code, words = _said(body)
    if code == "GA005" or status in (401, 403):
        return LoginEnded(f"Groww no longer takes this login. Connect again. {words}".strip())
    if code == "GA004":
        return _NotFound(f"Groww can't find this. {words}".strip())
    if code == "GA001" or (code == "GA006" and status < 500):
        return Rejected(f"Groww refused this. {words}".strip())
    return None


def _order_error(status: int, body: Any) -> BrokerError | None:
    code, _ = _said(body)
    if code == "GA007":
        # An order with our id is there already, so this is no plain refusal.
        return OutcomeUnknown("Groww already has an order with this id. Look it up.")
    if code in ("GA000", "GA003"):
        return OutcomeUnknown("Groww failed, so it isn't known whether it got this.")
    return _error(status, body)


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "X-API-VERSION": "1.0"}


def _key(keys: Keys, name: str) -> str:
    value = keys.get(name, "").strip()
    if not (value and value.isascii() and value.isprintable() and " " not in value):
        raise BrokerError("Give the API key and API secret as Groww's API keys page shows them.")
    return value


class Groww:
    """Reads one person's account. The session token is Groww's own access token."""

    id = "groww"
    title = "Groww"
    sample = False
    demo = False
    markets: tuple[str, ...] = ("NSE", "BSE")
    currencies: tuple[str, ...] = ("INR",)
    notice = (
        "This is your real Groww account. It reads your account number, holdings, today's share "
        "positions and your cash. Groww sends no current prices with them, and futures and options "
        "aren't shown. You need Groww's paid Trade API and your own API key and secret from it. "
        "Approve the key on Groww's API keys page and connect again each day, because each login "
        "ends at 6 in the morning. Groww's terms may limit sharing API keys with third parties, so "
        "you may need its written approval first."
    )
    keys: tuple[KeyField, ...] = (
        KeyField(name="api_key", label="API key"),
        KeyField(name="api_secret", label="API secret"),
    )

    def __init__(self, client: httpx.AsyncClient, clock: Callable[[], datetime]) -> None:
        self._wire = Wire("Groww", _API, _READS, client, error=_error)
        self._clock = clock

    def login_url(self, state: str, keys: Keys) -> str | None:
        return None

    async def exchange(self, code: str, keys: Keys) -> BrokerSession:
        api_key, secret = _key(keys, "api_key"), _key(keys, "api_secret")
        now = self._clock()
        timestamp = str(int(now.timestamp()))
        try:
            answer = await self._wire.request(
                "POST",
                "/token/api/access",
                headers={"Authorization": f"Bearer {api_key}"},
                body={
                    "key_type": "approval",
                    "checksum": hashlib.sha256(f"{secret}{timestamp}".encode()).hexdigest(),
                    "timestamp": timestamp,
                },
                changes=False,
            )
        except LoginEnded as error:
            raise LoginEnded(
                "Groww didn't take this key. Approve it for today on Groww's API keys page, then "
                "connect again."
            ) from error
        token = _read(_Login, answer).token
        user = await self._wire.request("GET", "/user/detail", headers=_headers(token))
        return BrokerSession(
            token=SecretStr(token),
            account_label=_read(_Answer[_User], user).payload.ucc,
            expires_at=next_login_end(now),
        )

    async def portfolio(self, token: str) -> Portfolio:
        headers = _headers(token)
        held, positions, margins = await asyncio.gather(
            self._wire.request("GET", "/holdings/user", headers=headers),
            self._wire.request("GET", "/positions/user", headers=headers, params=_SHARES),
            self._wire.request("GET", "/margins/detail/user", headers=headers),
        )
        return Portfolio(
            holdings=[
                # Groww doesn't say which exchange a held share is from.
                _holding(row.trading_symbol, "NSE/BSE", row.quantity, row.average_price)
                for row in _read(_Answer[_Holdings], held).payload.holdings
            ],
            positions=[
                # Groww's docs don't say if this price is in rupees or paise. Taken as rupees, as
                # its order prices are; check it against a real account.
                _holding(row.trading_symbol, row.exchange, row.quantity, row.net_price)
                for row in _read(_Answer[_Positions], positions).payload.positions
                if row.quantity
            ],
            cash=[
                Cash(currency="INR", amount=_read(_Answer[_Margins], margins).payload.clear_cash)
            ],
            as_of=self._clock().astimezone(IST).date(),
        )

    async def logout(self, token: str) -> None:
        """Groww documents no way to end a login early. It ends by itself at 6 in the morning."""


def _holding(symbol: str, market: str, quantity: Decimal, average_price: Decimal) -> Holding:
    return Holding(
        symbol=symbol,
        market=market,
        asset_type="equity",  # Groww doesn't tell a fund from a share here.
        currency="INR",
        quantity=quantity,
        multiplier=1,
        average_price=average_price,
    )


class GrowwTrader:
    """Limit orders for delivery. Our id goes along as the order reference, and Groww refuses to
    take the same one twice."""

    id = "groww"
    demo = False
    exchanges: tuple[Exchange, ...] = ("NSE", "BSE")

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._wire = Wire("Groww", _API, _ORDERS, client, error=_order_error)

    async def place(self, token: str, order: LiveOrder) -> str:
        if order.exchange not in self.exchanges:
            raise Rejected("Groww takes orders for NSE and BSE only.")
        answer = await self._wire.request(
            "POST",
            "/order/create",
            headers=_headers(token),
            body={
                "trading_symbol": order.symbol,
                "quantity": order.quantity,
                "price": order.price,
                "validity": "DAY",
                "exchange": order.exchange,
                "segment": "CASH",
                "product": "CNC",
                "order_type": "LIMIT",
                "transaction_type": order.side,
                "order_reference_id": order.client_order_id,
            },
        )
        placed = _changed(answer)
        if _ENDED.get(placed.order_status) == "rejected":
            raise Rejected(f"Groww refused this order. {said(placed.remark)}".strip())
        return placed.groww_order_id

    async def cancel(self, token: str, order_id: str) -> None:
        _changed(
            await self._wire.request(
                "POST",
                "/order/cancel",
                headers=_headers(token),
                body={"segment": "CASH", "groww_order_id": order_id},
            )
        )

    async def orders(self, token: str) -> list[BrokerOrder]:
        found: dict[str, BrokerOrder] = {}
        for page in range(_MOST_PAGES):
            answer = await self._wire.request(
                "GET",
                "/order/list",
                headers=_headers(token),
                params={**_SHARES, "page": str(page), "page_size": str(_PAGE)},
            )
            rows = _read(_Answer[_Orders], answer).payload.order_list
            found.update((row.groww_order_id, _order(row)) for row in rows)
            if len(rows) < _PAGE:
                return list(found.values())
        raise BrokerError("Groww has more orders than can be read here.")

    async def find(self, token: str, client_order_id: str) -> BrokerOrder | None:
        headers = _headers(token)
        try:
            answer = await self._wire.request(
                "GET",
                f"/order/status/reference/{client_order_id}",
                headers=headers,
                params=_SHARES,
            )
        except _NotFound:
            return None
        # The status has no symbol, side or price, so read the order itself as well.
        order_id = _read(_Answer[_Change], answer).payload.groww_order_id
        try:
            detail = await self._wire.request(
                "GET", f"/order/detail/{order_id}", headers=headers, params=_SHARES
            )
        except _NotFound as error:  # Groww has the order, so this must not read as a refusal.
            raise BrokerError("Groww has this order but can't show it yet. Try again.") from error
        order = _order(_read(_Answer[_Order], detail).payload)
        if order.client_order_id != client_order_id:
            raise BrokerError("Groww sent another order than the one asked for.")
        return order


def _changed(answer: Any) -> _Change:
    try:
        return _read(_Answer[_Change], answer).payload
    except BrokerError as error:
        raise OutcomeUnknown(
            "Groww sent an answer that can't be read, so it isn't known whether it did this."
        ) from error


def _order(row: _Order) -> BrokerOrder:
    return BrokerOrder(
        order_id=row.groww_order_id,
        client_order_id=row.order_reference_id,
        symbol=row.trading_symbol,
        side=row.transaction_type,
        quantity=row.quantity,
        filled_quantity=row.filled_quantity or 0,
        price=row.price or None,
        status="open" if row.order_status in _OPEN else _ENDED.get(row.order_status, "unknown"),
        broker_status=said(row.order_status),
    )


def connectors(
    client: httpx.AsyncClient, clock: Callable[[], datetime]
) -> tuple[list[Broker], list[Trader]]:
    return [Groww(client, clock)], [GrowwTrader(client)]
