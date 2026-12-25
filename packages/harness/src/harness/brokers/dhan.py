"""Dhan (DhanHQ v2): a real account and Dhan's sandbox, with a token the person pastes."""

from __future__ import annotations

import asyncio
import base64
import csv
import io
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import partial
from typing import Any

import httpx
from pydantic import AliasChoices, Field, SecretStr, TypeAdapter

from harness.brokers import Broker, BrokerSession, Cash, KeyField, Keys, Portfolio
from harness.brokers.errors import BrokerError, LoginEnded, OutcomeUnknown, Rejected
from harness.brokers.trading import BrokerOrder, Exchange, LiveOrder, Status, Trader
from harness.brokers.upstox import Row, SymbolList, add_id, checked, given, share
from harness.brokers.wire import Wire, said
from harness.calendar import IST
from harness.orders import Side

_NAME = "Dhan"
_LIVE = "https://api.dhan.co/v2"
_SANDBOX = "https://sandbox.dhan.co/v2"
_LIST = "https://images.dhan.co/api-data/api-scrip-master.csv"
_TOKEN_LASTS = timedelta(hours=24)

_CLIENT_ID = KeyField(name="client_id", label="Dhan client ID", secret=False)
_ACCESS_TOKEN = KeyField(name="access_token", label="Access token")


class _Nothing(Rejected):
    """Dhan has no rows, which it may tell as an error."""


def _failed(status: int, body: Any, *, changes: bool = False) -> BrokerError | None:
    row = body if isinstance(body, dict) else {}
    code, words = str(row.get("errorCode") or ""), said(row.get("errorMessage"))
    if 200 <= status < 300 and not code:
        return None
    if changes and (status >= 500 or status == 408 or code in ("DH-908", "DH-909", "DH-910")):
        return OutcomeUnknown("Dhan failed, so it isn't known whether it got this.")
    if status == 401 or code == "DH-901":
        return LoginEnded(f"Dhan doesn't take this token. Connect with a new one. {words}".strip())
    if "invalid ip" in words.lower():
        return Rejected(
            "Dhan takes orders only from the static IP address registered in your Dhan account."
        )
    if code in ("DH-907", "DH-1111") and not changes:
        return _Nothing(f"Dhan has no data for this. {words}".strip())
    if status >= 500 or status == 429 or (status >= 300 and not words):
        return None
    return Rejected(f"Dhan refused this: {words or 'it gave no reason.'}")


def _split(token: str) -> tuple[str, dict[str, str]]:
    """Our token holds the client id too, because an order has to name it."""
    client_id, _, access = token.partition(":")
    return client_id, {"access-token": access}


class _Funds(Row):
    client_id: str = Field(validation_alias="dhanClientId")
    # "availabel" is how Dhan spells it.
    available: Decimal = Field(
        validation_alias=AliasChoices("availabelBalance", "availableBalance")
    )


class _Held(Row):
    symbol: str = Field(validation_alias="tradingSymbol")
    exchange: str
    isin: str = ""
    quantity: Decimal = Field(validation_alias="totalQty")
    average: Decimal = Field(validation_alias="avgCostPrice")
    last: Decimal | None = Field(None, validation_alias="lastTradedPrice")


class _Position(Row):
    symbol: str = Field(validation_alias="tradingSymbol")
    segment: str = Field(validation_alias="exchangeSegment")
    quantity: Decimal = Field(validation_alias="netQty")
    average: Decimal = Field(validation_alias="costPrice")


_FUNDS = TypeAdapter(_Funds)
_HOLDINGS = TypeAdapter(list[_Held])
_POSITIONS = TypeAdapter(list[_Position])

_READS = (
    " It reads your shares and funds held, today's share positions and your cash. Futures and "
    "options are not shown. Dhan has no logout for apps: disconnecting makes this app forget the "
    "token, and Dhan's site can end it early."
)


class Dhan:
    sample = False
    markets: tuple[str, ...] = ("NSE", "BSE")
    currencies: tuple[str, ...] = ("INR",)
    keys: tuple[KeyField, ...] = (_CLIENT_ID, _ACCESS_TOKEN)

    def __init__(
        self, client: httpx.AsyncClient, clock: Callable[[], datetime], *, demo: bool
    ) -> None:
        self.demo = demo
        self.id = "dhan-sandbox" if demo else "dhan"
        self.title = "Dhan sandbox" if demo else "Dhan"
        self.notice = (
            "Dhan's own sandbox, for testing: no real money, and not today's market."
            " You need the sandbox client ID and access token from Dhan's developer site."
            " When the token runs out, paste a new one."
            if demo
            else "Your real Dhan account, with real money. You need your client ID and an access "
            "token made on Dhan's site under Trading & Data APIs. A token lasts 24 hours, so paste "
            "a new one each day."
        ) + _READS
        self._clock = clock
        self._wire = Wire(
            self.title,
            _SANDBOX if demo else _LIVE,
            ("GET /holdings", "GET /positions", "GET /fundlimit"),
            client,
            error=_failed,
        )

    def login_url(self, state: str, keys: Keys) -> str | None:
        return None

    async def exchange(self, code: str, keys: Keys) -> BrokerSession:
        client_id, access = given(keys, _CLIENT_ID), given(keys, _ACCESS_TOKEN)
        if not client_id.isalnum():
            raise BrokerError("Copy the Dhan client ID again: it has only digits and letters.")
        now = self._clock()
        ends = _token_end(access) or now + _TOKEN_LASTS
        if ends <= now:
            raise LoginEnded("This Dhan token has run out. Make a new one and paste it.")
        token = f"{client_id}:{access}"
        # Its sandbox has no profile call, so the funds call is the check of a token.
        funds = await self._funds(token)
        if not self.demo and funds.client_id != client_id:
            raise BrokerError("This token is for another Dhan client ID. Check both.")
        return BrokerSession(token=SecretStr(token), account_label=client_id, expires_at=ends)

    async def portfolio(self, token: str) -> Portfolio:
        held, positions, funds = await asyncio.gather(
            self._rows(_HOLDINGS, "/holdings", token),
            self._rows(_POSITIONS, "/positions", token),
            self._funds(token),
        )
        return Portfolio(
            holdings=[
                # "ALL" is a share held in the demat account, which either exchange would take.
                share(
                    row.symbol,
                    "NSE" if row.exchange == "ALL" else row.exchange,
                    row.isin,
                    row.quantity,
                    row.average,
                    row.last or None,
                )
                for row in held
                if row.quantity
            ],
            positions=[
                share(row.symbol, row.segment[:3], "", row.quantity, row.average, None)
                for row in positions
                if row.quantity and row.segment in ("NSE_EQ", "BSE_EQ")
            ],
            cash=[Cash(currency="INR", amount=funds.available)],
            as_of=self._clock().astimezone(IST).date(),
        )

    async def logout(self, token: str) -> None:
        return None  # Dhan has no call for it.

    async def _funds(self, token: str) -> _Funds:
        answer = await self._wire.request("GET", "/fundlimit", headers=_split(token)[1])
        return checked(self.title, _FUNDS, answer)

    async def _rows[T](self, shape: TypeAdapter[list[T]], path: str, token: str) -> list[T]:
        try:
            answer = await self._wire.request("GET", path, headers=_split(token)[1])
        except _Nothing:
            return []
        return checked(self.title, shape, answer)


def _token_end(access: str) -> datetime | None:
    """When the token says it ends. Only Dhan can check its signature, and does at each call."""
    try:
        part = access.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        return datetime.fromtimestamp(int(claims["exp"]), UTC)
    except (ValueError, KeyError, IndexError, TypeError, OverflowError, OSError):
        return None


class _Order(Row):
    order_id: str = Field(validation_alias="orderId")
    correlation_id: str | None = Field(None, validation_alias="correlationId")
    symbol: str = Field(validation_alias="tradingSymbol")
    side: Side = Field(validation_alias="transactionType")
    quantity: int
    filled: int = Field(validation_alias="filledQty")
    price: Decimal
    status: str = Field(validation_alias="orderStatus")


class _Placed(Row):
    order_id: str = Field(min_length=1, validation_alias="orderId")
    status: str = Field("", validation_alias="orderStatus")


_ORDERS = TypeAdapter(list[_Order])
_PLACED = TypeAdapter(_Placed)

_STATUS: dict[str, Status] = {
    "TRANSIT": "open",
    "PENDING": "open",
    "PART_TRADED": "open",
    "MODIFIED": "open",
    "TRIGGERED": "open",
    "TRADED": "filled",
    "CANCELLED": "cancelled",
    "EXPIRED": "cancelled",
    "REJECTED": "rejected",
}


class DhanTrader:
    exchanges: tuple[Exchange, ...] = ("NSE", "BSE")

    def __init__(self, client: httpx.AsyncClient, ids: SymbolList, *, demo: bool) -> None:
        self.demo = demo
        self.id = "dhan-sandbox" if demo else "dhan"
        self._ids = ids
        base = _SANDBOX if demo else _LIVE
        self._reads = Wire(_NAME, base, ("GET /orders",), client, error=_failed)
        self._changes = Wire(
            _NAME,
            base,
            ("POST /orders", "DELETE /orders/{id}"),
            client,
            error=partial(_failed, changes=True),
        )

    async def place(self, token: str, order: LiveOrder) -> str:
        if order.exchange not in self.exchanges:
            raise Rejected(f"Dhan has no {order.exchange} shares here.")
        client_id, headers = _split(token)
        body = {
            "dhanClientId": client_id,
            "correlationId": order.client_order_id,
            "transactionType": order.side,
            "exchangeSegment": f"{order.exchange}_EQ",
            "productType": "CNC",
            "orderType": "LIMIT",
            "validity": "DAY",
            "securityId": await self._ids.find(f"{order.exchange}:{order.symbol}"),
            "quantity": order.quantity,
            "disclosedQuantity": 0,
            "price": order.price,
            "triggerPrice": 0,
            "afterMarketOrder": False,
        }
        answer = await self._changes.request("POST", "/orders", headers=headers, body=body)
        try:
            placed = checked(_NAME, _PLACED, answer)
        except BrokerError as error:
            raise OutcomeUnknown("Dhan took this but gave no order number.") from error
        if placed.status == "REJECTED":
            raise Rejected("Dhan rejected this order. Its order book says why.")
        return placed.order_id

    async def cancel(self, token: str, order_id: str) -> None:
        await self._changes.request("DELETE", f"/orders/{order_id}", headers=_split(token)[1])

    async def orders(self, token: str) -> list[BrokerOrder]:
        answer = await self._reads.request("GET", "/orders", headers=_split(token)[1])
        return [
            BrokerOrder(
                order_id=row.order_id,
                client_order_id=row.correlation_id or None,
                symbol=row.symbol,
                side=row.side,
                quantity=row.quantity,
                filled_quantity=row.filled,
                price=row.price or None,
                status=_STATUS.get(row.status, "unknown"),
                broker_status=said(row.status),
            )
            for row in checked(_NAME, _ORDERS, answer)
        ]

    async def find(self, token: str, client_order_id: str) -> BrokerOrder | None:
        # From the day's book: Dhan doesn't say what its lookup by our id answers when it has none,
        # and an error taken for "none" could lead to a second order.
        orders = await self.orders(token)
        return next((o for o in orders if o.client_order_id == client_order_id), None)


def _security_ids(data: bytes) -> dict[str, str]:
    """``NSE:IDEA`` to Dhan's own number, for shares only."""
    rows = csv.reader(io.TextIOWrapper(io.BytesIO(data), "utf-8-sig", newline=""))
    ids: dict[str, str] = {}
    try:
        header = next(rows, [])
        at = [
            header.index(name)
            for name in (
                "SEM_EXM_EXCH_ID",
                "SEM_SEGMENT",
                "SEM_INSTRUMENT_NAME",
                "SEM_SERIES",
                "SEM_TRADING_SYMBOL",
                "SEM_SMST_SECURITY_ID",
            )
        ]
        for row in rows:
            if len(row) != len(header):
                continue
            exchange, segment, kind, series, symbol, security_id = (row[i].strip() for i in at)
            if segment != "E" or kind != "EQUITY" or not security_id.isdecimal():
                continue
            # NSE lists a company's bonds beside its shares. EQ and BE are the shares.
            if exchange == "BSE" or (exchange == "NSE" and series in ("EQ", "BE")):
                add_id(ids, f"{exchange}:{symbol}", security_id)
    except csv.Error as error:
        raise ValueError("not a CSV file") from error
    return ids


def connectors(
    client: httpx.AsyncClient, clock: Callable[[], datetime]
) -> tuple[list[Broker], list[Trader]]:
    ids = SymbolList(_NAME, _LIST, _security_ids, client, clock)
    return (
        [Dhan(client, clock, demo=False), Dhan(client, clock, demo=True)],
        [DhanTrader(client, ids, demo=False), DhanTrader(client, ids, demo=True)],
    )
