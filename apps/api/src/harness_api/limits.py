"""How often one client may start expensive work."""

from __future__ import annotations

from harness_api.cache import Cache
from harness_api.context import caller
from harness_api.http import ApiError

_WINDOW = 60.0
_STARTS = 30  # of a company sign-in, from one address, where a whole office may be
_TOOL_CALLS = 60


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

    async def company_sign_in(self, client: str) -> None:
        """Each start may ask the provider something, and nobody has to be signed in for it."""
        if await self._cache.hit(f"rate:company-sign-in:{client}", _WINDOW) > _STARTS:
            raise ApiError(
                429,
                "too_many_requests",
                "Too many sign-ins were started from here. Wait a minute and try again.",
                headers={"Retry-After": "60"},
            )

    async def tool(self) -> None:
        """A tool call by a person's own assistant, which can loop."""
        await self._spend("tool", _TOOL_CALLS, "tool calls")

    async def message(self) -> None:
        """Codes and test messages, which leave the server."""
        await self._spend("message", self._message, "messages")

    async def webhook(self) -> None:
        """What sends a webhook message or looks up its address. Counted apart from ``message``, so
        that trying out where alerts go doesn't use it up."""
        await self._spend("webhook", self._message, "webhook messages")

    async def _spend(self, kind: str, allowed: int, what: str) -> None:
        if await self._cache.hit(f"rate:{kind}:{caller().rate_key}", _WINDOW) > allowed:
            raise ApiError(
                429,
                "too_many_requests",
                f"That's more than {allowed} {what} in a minute. Wait a moment and try again.",
                headers={"Retry-After": "60"},
            )
