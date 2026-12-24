"""Asks an OpenBB service over HTTP. OpenBB itself is never imported here.

The service says its licence in ``/openapi.json``: Apache-2.0 from OpenBB 5 on, AGPLv3 before. So an
old one is refused, and so is one that carries an AGPL source.
"""

from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx
from harness.tools import ToolError

_LICENCE = "Apache-2.0"
_BANNED = ("yfinance", "econdb")
_MAX_BYTES = 8 * 1024 * 1024


class OpenBBError(ToolError):
    """It could not answer. The message is ours and safe to show."""


class NoAnswer(OpenBBError):
    """Nothing at the address answered at all."""


@dataclass(frozen=True, slots=True)
class Point:
    day: date
    value: float


class OpenBBClient:
    def __init__(
        self,
        base_url: str,
        username: str | None = None,
        password: str | None = None,
        *,
        timeout: float = 20.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            auth=httpx.BasicAuth(username, password) if username and password else None,
            timeout=httpx.Timeout(timeout, connect=min(3.0, timeout)),
            follow_redirects=False,  # a redirect would carry the password to another host
            transport=transport,
        )
        self._total = timeout

    async def close(self) -> None:
        await self._http.aclose()

    async def verify(self) -> None:
        """Raises unless it is a version we may use, with only the sources we may use."""
        schema = await self._get("/openapi.json")
        info = schema.get("info") if isinstance(schema, dict) else None
        licence = info.get("license") if isinstance(info, dict) else None
        name = licence.get("name") if isinstance(licence, dict) else None
        if name != _LICENCE:
            raise OpenBBError(
                "This is not OpenBB 5 or later, so its licence does not fit this app. "
                "Run the version in infra/openbb/requirements.txt."
            )
        providers = await self._get("/api/v1/coverage/providers")
        found = set(providers) if isinstance(providers, dict) else set()
        if banned := sorted(found.intersection(_BANNED)):
            raise OpenBBError(
                f"This service has openbb-{banned[0]}, whose AGPL licence does not fit this app. "
                "Remove it from the service."
            )
        if "fred" not in found:
            raise OpenBBError("This service lacks openbb-fred, where the series come from.")

    async def series(self, series_id: str, start: date) -> list[Point]:
        """Oldest first. Days without a value are left out."""
        params = {"symbol": series_id, "provider": "fred", "start_date": start.isoformat()}
        body = await self._get("/api/v1/economy/fred_series", params)
        rows = body.get("results") if isinstance(body, dict) else None
        if body is None:
            return []
        if not isinstance(rows, list):
            raise OpenBBError("OpenBB sent something other than a series.")
        points: dict[date, Point] = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            value = row.get(series_id)
            try:
                day = date.fromisoformat(str(row.get("date"))[:10])
            except ValueError:
                continue
            if isinstance(value, int | float) and math.isfinite(value) and value is not True:
                points[day] = Point(day, round(float(value), 4))  # as it is stored
        return [points[day] for day in sorted(points)]

    async def _get(self, path: str, params: dict[str, str] | None = None) -> Any:
        """None for "no data"."""
        try:
            async with asyncio.timeout(self._total):
                reply = await self._http.get(path, params=params)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise NoAnswer("Nothing answers at OPENBB_URL. Start the OpenBB service.") from None
        except (httpx.HTTPError, TimeoutError) as error:
            raise OpenBBError(f"OpenBB did not answer ({type(error).__name__}).") from None
        if reply.status_code == 204:
            return None
        if reply.status_code == 401:
            raise OpenBBError("OpenBB refused the name or the password in .env.")
        if "fred_api_key" in reply.text[:2000] and reply.status_code >= 400:
            raise OpenBBError("The OpenBB service has no FRED key. Set FRED_API_KEY for it.")
        if reply.status_code != 200:
            raise OpenBBError(f"OpenBB answered with the error {reply.status_code}.")
        if len(reply.content) > _MAX_BYTES:
            raise OpenBBError("OpenBB sent more than a series should hold.")
        try:
            return reply.json()
        except ValueError:
            raise OpenBBError("OpenBB sent something that is not JSON.") from None


__all__ = ["NoAnswer", "OpenBBClient", "OpenBBError", "Point"]
