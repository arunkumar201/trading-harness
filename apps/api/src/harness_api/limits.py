"""How often one client may start expensive work."""

from __future__ import annotations

from harness_api.cache import Cache
from harness_api.context import caller
from harness_api.http import ApiError

_WINDOW = 60.0


class RateLimits:
    def __init__(self, cache: Cache, *, chat: int, backtests: int) -> None:
        self._cache = cache
        self._chat = chat
        self._backtests = backtests
        self._message = 5

    async def chat(self) -> None:
        await self._spend("chat", self._chat, "chat messages")

    async def backtest(self) -> None:
        await self._spend("backtest", self._backtests, "backtests")

    async def message(self) -> None:
        """Codes and test messages, which leave the server."""
        await self._spend("message", self._message, "messages")

    async def _spend(self, kind: str, allowed: int, what: str) -> None:
        if await self._cache.hit(f"rate:{kind}:{caller().rate_key}", _WINDOW) > allowed:
            raise ApiError(
                429,
                "too_many_requests",
                f"That's more than {allowed} {what} in a minute. Wait a moment and try again.",
                headers={"Retry-After": "60"},
            )
