"""Upstox: a real account, with the person's own API app.

Also here, for any broker that wants its own id for a share: :class:`SymbolList`.
"""

from __future__ import annotations

import asyncio
import json
import re
import zlib
from collections.abc import Callable, Mapping
from contextlib import suppress
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from functools import partial
from typing import Any
from urllib.parse import urlencode

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, TypeAdapter, ValidationError

from harness.brokers import Broker, BrokerSession, Cash, Holding, KeyField, Keys, Portfolio
from harness.brokers.errors import BrokerError, LoginEnded, OutcomeUnknown, Rejected
from harness.brokers.trading import BrokerOrder, Exchange, LiveOrder, Status, Trader
from harness.brokers.wire import Wire, said
from harness.calendar import IST
from harness.orders import Side

_API = "https://api.upstox.com"
_LOGIN_ENDS = time(3, 30)
_LISTS: dict[Exchange, str] = {
    "NSE": "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz",
    "BSE": "https://assets.upstox.com/market-quote/instruments/exchange/BSE.json.gz",
}
_PAISA = Decimal("0.01")


# Used by every connector that looks shares up in a broker's own list.

_LIST_SECONDS = 90
_LIST_MOST_BYTES = 256 * 1024 * 1024  # unpacked
_LIST_RENEWED = timedelta(hours=6, minutes=30)  # brokers renew their lists at about 06:00


class SymbolList:
    """A broker's own ids for shares, from its public list. Fetched when first needed each day."""

    def __init__(
        self,
        name: str,
        url: str,
        read: Callable[[bytes], dict[str, str]],
        client: httpx.AsyncClient,
        clock: Callable[[], datetime],
    ) -> None:
        self._name, self._url, self._read = name, url, read
        self._client, self._clock = client, clock
        self._lock = asyncio.Lock()
        self._day: date | None = None
        self._ids: dict[str, str] = {}

    async def find(self, symbol: str) -> str:
        async with self._lock:
            day = (self._clock().astimezone(IST) - _LIST_RENEWED).date()
            if self._day != day:
                self._ids = await self._fetch()
                self._day = day
        if not (found := self._ids.get(symbol)):
            raise Rejected(f"{self._name} doesn't list {symbol} there, so nothing was sent.")
        return found

    async def _fetch(self) -> dict[str, str]:
        data = bytearray()
        try:
            async with (
                asyncio.timeout(_LIST_SECONDS),
                self._client.stream("GET", self._url, headers={"Accept": "*/*"}) as answer,
            ):
                if answer.status_code != 200:
                    raise ValueError("no list")
                async for chunk in answer.aiter_bytes():
                    data += chunk
                    if len(data) > _LIST_MOST_BYTES:
                        raise ValueError("too large")
            # A thread is enough only while ``read`` runs Python for each row, which lets others in.
            ids = await asyncio.to_thread(self._read, bytes(data))
            if not ids:
                raise ValueError("empty")
        except (httpx.HTTPError, TimeoutError, ValueError, RecursionError) as error:
            raise BrokerError(
                f"{self._name}'s list of shares can't be read now, so nothing was sent."
            ) from error
        return ids


def add_id(ids: dict[str, str], symbol: str, found: str) -> None:
    """A symbol with two different ids gets none: a guess could trade the wrong thing."""
    ids[symbol] = found if ids.get(symbol, found) == found else ""


class Row(BaseModel):
    """Part of a broker's answer."""

    model_config = ConfigDict(coerce_numbers_to_str=True)


def checked[T](name: str, shape: TypeAdapter[T], data: object) -> T:
    try:
        return shape.validate_python(data)
    except ValidationError:
        # Not chained: the details would repeat the person's account data.
        raise BrokerError(f"{name} sent an answer that can't be read.") from None


def given(keys: Keys, field: KeyField) -> str:
    value = keys.get(field.name, "").strip()
    if not re.fullmatch(r"[!-~]+", value):
        raise BrokerError(f"Copy the {field.label} again: it is empty or has odd characters.")
    return value


def share(
    symbol: str, market: str, isin: str, quantity: Decimal, average: Decimal, last: Decimal | None
) -> Holding:
    return Holding(
        symbol=symbol,
        market=market,
        asset_type="etf" if isin.startswith("INF") else "equity",  # INF: units of a fund
        currency="INR",
        quantity=quantity,
        multiplier=1,
        average_price=average,
        last_price=last,
        value=None if last is None else (last * quantity).quantize(_PAISA),
        profit=None if last is None else ((last - average) * quantity).quantize(_PAISA),
    )


# Upstox itself.


class _Closed(Rejected):
    """Upstox shuts this service for part of the night."""


_BAD_LOGIN = {"UDAPI100050", "UDAPI100016", "UDAPI100073"}


def _failed(status: int, body: Any, *, changes: bool = False) -> BrokerError | None:
    row = body if isinstance(body, dict) else {}
    if 200 <= status < 300 and row.get("status") != "error":
        return None
    errors = row.get("errors")
    first = errors[0] if isinstance(errors, list) and errors else None
    first = first if isinstance(first, dict) else {}
    code, words = str(first.get("error_code") or first.get("errorCode")), said(first.get("message"))
    if changes and (status >= 500 or status == 408 or code == "UDAPI100500"):
        return OutcomeUnknown("Upstox failed, so it isn't known whether it got this.")
    if status == 401 or code in _BAD_LOGIN:
        return LoginEnded(f"Upstox doesn't take this login. Connect again. {words}".strip())
    if code == "UDAPI1154":
        return Rejected(
            "Upstox takes orders only from the static IP address registered in your Upstox app."
        )
    if status == 423:
        return _Closed("Upstox has closed this for the night. Try again after 05:30.")
    if status >= 500 or status == 429 or (status >= 300 and not words):
        return None
    return Rejected(f"Upstox refused this: {words or 'it gave no reason.'}")


def _data(answer: Any) -> Any:
    """Its documents show the order book both bare and wrapped in ``data``."""
    return answer.get("data") if isinstance(answer, dict) else answer


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class _Login(Row):
    access_token: str = Field(min_length=1)


class _Profile(Row):
    user_id: str = Field(min_length=1)


class _Held(Row):
    trading_symbol: str
    exchange: str
    instrument_token: str
    """Such as ``NSE_EQ|INE528G01035``."""
    quantity: Decimal
    average_price: Decimal
    last_price: Decimal | None


class _Position(_Held):
    average_price: Decimal | None  # type: ignore[assignment]  # Upstox leaves it out at times
    buy_price: Decimal
    sell_price: Decimal


class _CashPart(Row):
    total: Decimal


class _Available(Row):
    cash_available_to_trade: _CashPart


class _Funds(Row):
    available_to_trade: _Available


_LOGIN = TypeAdapter(_Login)
_PROFILE = TypeAdapter(_Profile)
_HOLDINGS = TypeAdapter(list[_Held])
_POSITIONS = TypeAdapter(list[_Position])
_FUNDS = TypeAdapter(_Funds)

_KEY = KeyField(name="api_key", label="API key")
_SECRET = KeyField(name="api_secret", label="API secret")
_REDIRECT = KeyField(name="redirect_url", label="Redirect URL", secret=False)


class Upstox:
    id = "upstox"
    title = "Upstox"
    sample = False
    demo = False
    markets: tuple[str, ...] = ("NSE", "BSE")
    currencies: tuple[str, ...] = ("INR",)
    notice = (
        "Your real Upstox account, with real money. It reads your profile, your shares and funds "
        "held, today's share positions and your cash. Futures and options are not shown, and cash "
        "is missing from midnight to 05:30. You need an app made at Upstox's developer page, with "
        "its API key, secret and redirect URL. Upstox ends each login at 03:30, so log in again "
        "each day."
    )
    keys: tuple[KeyField, ...] = (_KEY, _SECRET, _REDIRECT)

    def __init__(self, client: httpx.AsyncClient, clock: Callable[[], datetime]) -> None:
        self._clock = clock
        self._wire = Wire(
            self.title,
            _API,
            (
                "POST /v2/login/authorization/token",
                "GET /v2/user/profile",
                "GET /v2/portfolio/long-term-holdings",
                "GET /v2/portfolio/short-term-positions",
                "GET /v3/user/get-funds-and-margin",
                "DELETE /v2/logout",
            ),
            client,
            error=_failed,
        )

    def login_url(self, state: str, keys: Keys) -> str | None:
        query = {
            "response_type": "code",
            "client_id": given(keys, _KEY),
            "redirect_uri": given(keys, _REDIRECT),
            "state": state,
        }
        return f"{_API}/v2/login/authorization/dialog?{urlencode(query)}"

    async def exchange(self, code: str, keys: Keys) -> BrokerSession:
        form = {
            "code": code,
            "client_id": given(keys, _KEY),
            "client_secret": given(keys, _SECRET),
            "redirect_uri": given(keys, _REDIRECT),
            "grant_type": "authorization_code",
        }
        now = self._clock()
        answer = await self._wire.request(
            "POST", "/v2/login/authorization/token", form=form, changes=False
        )
        token = checked(self.title, _LOGIN, answer).access_token
        profile = await self._get(_PROFILE, "/v2/user/profile", token)
        return BrokerSession(
            token=SecretStr(token), account_label=profile.user_id, expires_at=_login_end(now)
        )

    async def portfolio(self, token: str) -> Portfolio:
        held, positions, cash = await asyncio.gather(
            self._get(_HOLDINGS, "/v2/portfolio/long-term-holdings", token),
            self._get(_POSITIONS, "/v2/portfolio/short-term-positions", token),
            self._cash(token),
        )
        return Portfolio(
            holdings=[_share(row, row.average_price) for row in held if row.quantity],
            positions=[
                _share(row, _average(row))
                for row in positions
                if row.quantity and row.instrument_token.startswith(("NSE_EQ|", "BSE_EQ|"))
            ],
            cash=cash,
            as_of=self._clock().astimezone(IST).date(),
        )

    async def logout(self, token: str) -> None:
        with suppress(LoginEnded):  # already out
            await self._wire.request("DELETE", "/v2/logout", headers=_bearer(token), changes=False)

    async def _cash(self, token: str) -> list[Cash]:
        try:
            funds = await self._get(
                _FUNDS, "/v3/user/get-funds-and-margin", token, {"Api-Version": "3.0"}
            )
        except _Closed:
            return []
        amount = funds.available_to_trade.cash_available_to_trade.total
        return [Cash(currency="INR", amount=amount)]

    async def _get[T](
        self, shape: TypeAdapter[T], path: str, token: str, extra: Mapping[str, str] | None = None
    ) -> T:
        answer = await self._wire.request("GET", path, headers=_bearer(token) | dict(extra or {}))
        return checked(self.title, shape, _data(answer))


def _login_end(now: datetime) -> datetime:
    local = now.astimezone(IST)
    end = datetime.combine(local.date(), _LOGIN_ENDS, IST)
    return (end if end > local else end + timedelta(days=1)).astimezone(UTC)


def _average(row: _Position) -> Decimal:
    if row.average_price is not None:
        return row.average_price
    return row.buy_price if row.quantity > 0 else row.sell_price


def _share(row: _Held, average: Decimal) -> Holding:
    isin = row.instrument_token.partition("|")[2]
    return share(row.trading_symbol, row.exchange, isin, row.quantity, average, row.last_price)


class _Order(Row):
    order_id: str
    tag: str | None = None
    trading_symbol: str
    transaction_type: Side
    quantity: int
    filled_quantity: int
    price: Decimal
    status: str


class _Placed(Row):
    order_ids: list[str] = Field(min_length=1, max_length=1)


_ORDERS = TypeAdapter(list[_Order])
_PLACED = TypeAdapter(_Placed)

_OPEN = (
    "validation pending",
    "modify validation pending",
    "modify pending",
    "trigger pending",
    "put order req received",
    "after market order req received",
    "modify after market order req received",
    "open",
    "open pending",
    "modified",
    "not modified",
    "cancel pending",
    "not cancelled",
)
_STATUS: dict[str, Status] = {
    "complete": "filled",
    "rejected": "rejected",
    "cancelled": "cancelled",
    "cancelled after market order": "cancelled",
    **{word: "open" for word in _OPEN},
}


class UpstoxTrader:
    id = Upstox.id
    demo = Upstox.demo
    exchanges: tuple[Exchange, ...] = ("NSE", "BSE")

    def __init__(self, client: httpx.AsyncClient, clock: Callable[[], datetime]) -> None:
        self._reads = Wire(
            Upstox.title, _API, ("GET /v2/order/retrieve-all",), client, error=_failed
        )
        self._changes = Wire(
            Upstox.title,
            "https://api-hft.upstox.com",
            ("POST /v3/order/place", "DELETE /v3/order/cancel"),
            client,
            error=partial(_failed, changes=True),
        )
        self._lists = {
            exchange: SymbolList(
                Upstox.title, url, partial(_instrument_keys, exchange), client, clock
            )
            for exchange, url in _LISTS.items()
        }

    async def place(self, token: str, order: LiveOrder) -> str:
        if order.exchange not in self._lists:
            raise Rejected(f"Upstox has no {order.exchange} shares here.")
        body = {
            "instrument_token": await self._lists[order.exchange].find(order.symbol),
            "transaction_type": order.side,
            "quantity": order.quantity,
            "order_type": "LIMIT",
            "price": order.price,
            "product": "D",
            "validity": "DAY",
            "tag": order.client_order_id,
            "disclosed_quantity": 0,
            "trigger_price": 0,
            "is_amo": False,
            "slice": False,
        }
        answer = await self._changes.request(
            "POST", "/v3/order/place", headers=_bearer(token), body=body
        )
        try:
            return checked(Upstox.title, _PLACED, _data(answer)).order_ids[0]
        except BrokerError as error:
            raise OutcomeUnknown("Upstox took this but gave no order number.") from error

    async def cancel(self, token: str, order_id: str) -> None:
        await self._changes.request(
            "DELETE", "/v3/order/cancel", headers=_bearer(token), params={"order_id": order_id}
        )

    async def orders(self, token: str) -> list[BrokerOrder]:
        answer = await self._reads.request("GET", "/v2/order/retrieve-all", headers=_bearer(token))
        return [
            BrokerOrder(
                order_id=row.order_id,
                client_order_id=row.tag or None,
                symbol=row.trading_symbol.removesuffix("-EQ"),
                side=row.transaction_type,
                quantity=row.quantity,
                filled_quantity=row.filled_quantity,
                price=row.price or None,
                status=_STATUS.get(row.status.lower(), "unknown"),
                broker_status=said(row.status),
            )
            for row in checked(Upstox.title, _ORDERS, _data(answer))
        ]

    async def find(self, token: str, client_order_id: str) -> BrokerOrder | None:
        # From the day's book: the history by tag has a row for each step, in no stated order.
        orders = await self.orders(token)
        return next((o for o in orders if o.client_order_id == client_order_id), None)


def _instrument_keys(exchange: Exchange, data: bytes) -> dict[str, str]:
    if data[:2] == b"\x1f\x8b":
        unpack = zlib.decompressobj(wbits=31)
        try:
            data = unpack.decompress(data, _LIST_MOST_BYTES)
        except zlib.error as error:
            raise ValueError("not a gzip file") from error
        if not unpack.eof:
            raise ValueError("cut short or too large")
    ids: dict[str, str] = {}
    segment = f"{exchange}_EQ"

    def keep(row: dict[str, Any]) -> None:
        """Runs for each row, so memory stays small and the event loop gets its turn."""
        symbol, key = row.get("trading_symbol"), row.get("instrument_key")
        if row.get("segment") != segment or not isinstance(symbol, str) or not isinstance(key, str):
            return
        # NSE lists a company's bonds beside its shares. EQ and BE are the shares.
        if exchange == "NSE" and row.get("instrument_type") not in ("EQ", "BE"):
            return
        if key.startswith(f"{segment}|"):
            add_id(ids, symbol, key)

    json.loads(data, object_hook=keep)
    return ids


def connectors(
    client: httpx.AsyncClient, clock: Callable[[], datetime]
) -> tuple[list[Broker], list[Trader]]:
    return [Upstox(client, clock)], [UpstoxTrader(client, clock)]
