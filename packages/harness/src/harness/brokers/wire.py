"""HTTPS to one broker's fixed host, for the listed requests and no others.

A connector that only reads lists only reads here, so it can't place an order even by mistake. Money
in an answer is read as ``Decimal``. A request that changes something is never sent twice.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Mapping
from decimal import Decimal
from typing import Any

import httpx

from harness.brokers.errors import BrokerError, LoginEnded, OutcomeUnknown, Rejected

_SECONDS = 10.0
_CONNECT_SECONDS = 5.0
_MOST_BYTES = 8 * 1024 * 1024
_HOLE = r"[A-Za-z0-9_-]+"  # what may stand in "{id}": no slash and no dots

ErrorReader = Callable[[int, Any], "BrokerError | None"]
"""A connector's own reading of a failed answer: its status and body. None for the usual one."""


def new_client(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    """One for the whole process, so that connections to a broker are kept and used again.

    ``transport`` stands in for the internet in tests.
    """
    return httpx.AsyncClient(
        transport=transport,
        timeout=httpx.Timeout(_SECONDS, connect=_CONNECT_SECONDS),
        limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
        follow_redirects=False,
        trust_env=False,
        headers={"User-Agent": "trading-harness", "Accept": "application/json"},
    )


class _NoQueryInLogs(logging.Filter):
    """httpx logs each address, and some brokers take a token in it."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                a.copy_with(query=None) if isinstance(a, httpx.URL) and a.query else a
                for a in record.args
            )
        return True


logging.getLogger("httpx").addFilter(_NoQueryInLogs())


class Wire:
    def __init__(
        self,
        name: str,
        base: str,
        allow: tuple[str, ...],
        client: httpx.AsyncClient,
        *,
        error: ErrorReader | None = None,
    ) -> None:
        """``allow`` holds lines such as ``"GET /orders/{id}"``."""
        self.name = name
        self.base = base.rstrip("/")
        self._client = client
        self._error = error
        self._allow = tuple(
            (method, re.compile(re.sub(r"\\\{\w+\\\}", _HOLE, re.escape(path))))
            for method, path in (line.split(" ", 1) for line in allow)
        )

    async def request(
        self,
        method: str,
        path: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str] | None = None,
        form: Mapping[str, str] | None = None,
        body: Mapping[str, Any] | None = None,
        changes: bool | None = None,
    ) -> Any:
        """The decoded answer. ``changes`` says whether the request changes something at the broker;
        it is taken as true for all but GET. Say false for a POST that only logs in."""
        if not any(m == method and shape.fullmatch(path) for m, shape in self._allow):
            raise RuntimeError(f"{self.name} may not send {method} {path}")
        changes = method != "GET" if changes is None else changes
        content = None
        sent = dict(headers or {})
        if body is not None:
            content = json.dumps(body, default=_number).encode()
            sent["Content-Type"] = "application/json"
        for attempt in (1, 2):
            try:
                answer = await self._client.request(
                    method,
                    self.base + path,
                    headers=sent,
                    params=params,
                    data=form,
                    content=content,
                )
            except (httpx.ConnectError, httpx.ConnectTimeout) as error:
                # It never left, so sending once more is safe even for a change.
                if attempt == 1:
                    continue
                raise BrokerError(f"{self.name} can't be reached. Try again soon.") from error
            except httpx.HTTPError as error:
                if changes:
                    raise OutcomeUnknown(
                        f"{self.name} didn't answer, so it isn't known whether it got this."
                    ) from error
                if attempt == 1:
                    continue
                raise BrokerError(f"{self.name} didn't answer. Try again soon.") from error
            return self._read(answer, changes)
        raise AssertionError("not reached")

    def _read(self, answer: httpx.Response, changes: bool) -> Any:
        status = answer.status_code
        data: Any = None
        if len(answer.content) <= _MOST_BYTES:
            try:
                data = json.loads(answer.content, parse_float=Decimal)
            except ValueError:
                data = None
        if self._error is not None and (known := self._error(status, data)) is not None:
            raise known
        if 200 <= status < 300:
            if data is not None or not answer.content:
                return data
            if changes:
                raise OutcomeUnknown(f"{self.name} sent an answer that can't be read.")
            raise BrokerError(f"{self.name} sent an answer that can't be read.")
        if status in (401, 403):
            raise LoginEnded(f"{self.name} no longer takes this login. Connect again.")
        if status == 429:
            raise Rejected(f"{self.name} got too many requests. Try again in a moment.")
        if status == 408 or status >= 500:  # a timed-out change may still have arrived
            if changes:
                raise OutcomeUnknown(f"{self.name} failed, so it isn't known whether it got this.")
            raise BrokerError(f"{self.name} has a fault now. Try again soon.")
        raise Rejected(f"{self.name} refused this.")


def said(message: object) -> str:
    """A broker's own words, short and on one line, to add after ours."""
    line = "".join(c if c.isprintable() else " " for c in str(message or ""))
    return " ".join(line.split())[:200]


def _number(value: object) -> object:
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    raise TypeError(f"can't send a {type(value).__name__}")
