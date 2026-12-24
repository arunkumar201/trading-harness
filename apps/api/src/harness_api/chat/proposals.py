"""Changes the chat may suggest but never make: an alert, watched stocks, or a fact to keep.

Like an order draft, a proposal changes nothing. The web app shows it on a card, and a person's
press there makes the change through the same call as the screens, under that person's own role.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Annotated, Any, Literal

from harness.market import MarketDataProvider, listings
from harness.tools import Health, Tool, ToolError, ToolInput, ToolResult
from pydantic import Field

from harness_api.chat.plain import percent, rupees

_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
Condition = Literal["price_above", "price_below", "move_up", "move_down", "move_any"]

# The person's own message has to be about it. Text from outside can't bring up a card by itself.
ASKED_FOR: Mapping[str, re.Pattern[str]] = {
    "propose_alert": re.compile(
        r"\b(alerts?|notify|warn|remind|ping|let me know|tell me (?:when|if))\b", re.IGNORECASE
    ),
    "propose_watchlist_change": re.compile(r"\bwatch(?:ing|[- ]?list)?\b", re.IGNORECASE),
    "propose_schedule": re.compile(
        r"\b(schedule|(?:every|each) (?:day|morning|evening|night|week|weekday|monday|tuesday"
        r"|wednesday|thursday|friday|saturday|sunday)s?"
        r"|(?:daily|weekly) (?:report|summary|check|update))\b",
        re.IGNORECASE,
    ),
    "propose_memory": re.compile(
        r"\b(remember|memori[sz]e|keep (?:this |that )?in mind|note that|don'?t forget|from now on"
        r"|i(?: am|'m| prefer| only| always| never| usually))\b",
        re.IGNORECASE,
    ),
}


class AlertInput(ToolInput):
    symbol: str = Field(min_length=1, max_length=40, description="For example RELIANCE.")
    condition: Condition = Field(
        description="price_above and price_below take a price in rupees. move_up, move_down and "
        "move_any take a move in percent from the previous close."
    )
    level: Decimal = Field(gt=0, le=10_000_000, description="The price in INR, or the percent.")


class WatchlistInput(ToolInput):
    action: Literal["add", "remove"]
    symbols: list[str] = Field(min_length=1, max_length=20)


class ScheduleInput(ToolInput):
    text: str = Field(
        min_length=3,
        max_length=1000,
        description="What the assistant should look at each time, in the person's words.",
    )
    at: str = Field(
        default="18:00",
        pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$",
        description="Time in India, such as 18:00.",
    )
    weekdays: list[Annotated[int, Field(ge=0, le=6)]] = Field(
        default_factory=list, max_length=7, description="0 is Monday. Empty: every day."
    )


class MemoryInput(ToolInput):
    fact: str = Field(
        min_length=1,
        max_length=300,
        description="One short fact about the person, in their words, such as their risk limit.",
    )


class ProposalConnector:
    name = "proposals"
    title = "Suggested changes"

    def __init__(self, provider: MarketDataProvider) -> None:
        self._provider = provider

    def tools(self) -> Iterable[Tool]:
        return (
            Tool(
                name="propose_alert",
                description="Suggest a price alert for the person to confirm on a card. It creates "
                "nothing. Only use it when the person asked to be told about a price or a move.",
                input_model=AlertInput,
                handler=self._alert,
            ),
            Tool(
                name="propose_watchlist_change",
                description="Suggest adding stocks to the watchlist or removing them, for the "
                "person to confirm on a card. It changes nothing.",
                input_model=WatchlistInput,
                handler=self._watchlist,
            ),
            Tool(
                name="propose_schedule",
                description="Suggest a schedule: something for the assistant to look at on chosen "
                "days and report on, for the person to confirm on a card. It saves nothing. A "
                "scheduled run only reads. Only use it when the person asked for something "
                "regular.",
                input_model=ScheduleInput,
                handler=self._schedule,
            ),
            Tool(
                name="propose_memory",
                description="Suggest a lasting fact about the person to remember, for them to "
                "confirm on a card. It saves nothing. Only use it for what they told you about "
                "themselves or asked you to remember.",
                input_model=MemoryInput,
                handler=self._memory,
            ),
        )

    async def status(self) -> tuple[Health, str]:
        return (
            Health.OK,
            "Alerts, watchlist changes, schedules and facts to remember wait on a card until you "
            "confirm.",
        )

    async def _known(self, symbols: list[str]) -> list[str]:
        names = {i.symbol for i in await asyncio.to_thread(listings, self._provider)}
        asked = list(dict.fromkeys(s.strip().upper().removeprefix("NSE:") for s in symbols))
        if missing := [s for s in asked if s not in names]:
            raise ToolError(f"There are no prices here for {', '.join(missing)}.")
        return asked

    async def _alert(self, asked: AlertInput) -> ToolResult:
        (symbol,) = await self._known([asked.symbol])
        if asked.condition.startswith("move") and asked.level > 100:
            raise ToolError("A move in percent can be 100 at most.")
        words = alert_words(symbol, asked.condition, asked.level)
        level = float(asked.level)
        trigger: dict[str, Any] = (
            {"kind": "price_level", "side": asked.condition.removeprefix("price_"), "level": level}
            if asked.condition.startswith("price")
            else {
                "kind": "percent_move",
                "direction": {"move_up": "up", "move_down": "down"}.get(asked.condition, "either"),
                "pct": level,
            }
        )
        instrument = symbol if ":" in symbol else f"NSE:{symbol}"
        return self._proposal(
            f"Suggested alert, not set: tell you when {words}.",
            {
                "kind": "alert",
                "symbol": symbol,
                "alert": {"name": words[:80], "instrument_id": instrument, "trigger": trigger},
            },
        )

    async def _watchlist(self, asked: WatchlistInput) -> ToolResult:
        symbols = await self._known(asked.symbols)
        verb, side = ("add", "to") if asked.action == "add" else ("remove", "from")
        return self._proposal(
            f"Suggested change, not made: {verb} {', '.join(symbols)} {side} your watchlist.",
            {"kind": "watchlist", "action": asked.action, "symbols": symbols},
        )

    async def _schedule(self, asked: ScheduleInput) -> ToolResult:
        text = asked.text.strip()
        if text.startswith("/"):
            raise ToolError("Write what to look at in words. Commands don't work in a schedule.")
        days = sorted(set(asked.weekdays))
        names = ", ".join(_WEEKDAYS[day] for day in days) or "day"
        return self._proposal(
            f"Suggested schedule, not saved: every {names} at {asked.at} IST.",
            {"kind": "schedule", "text": text, "at": asked.at, "weekdays": days},
        )

    async def _memory(self, asked: MemoryInput) -> ToolResult:
        fact = " ".join(asked.fact.split())
        if not fact:
            raise ToolError("There is nothing to remember in that.")
        return self._proposal(
            f"Suggested to remember, not saved: {fact}", {"kind": "memory", "fact": fact}
        )

    def _proposal(self, summary: str, proposal: dict[str, Any]) -> ToolResult:
        return ToolResult(
            summary=f"{summary} The person must confirm it.",
            data={"proposal": proposal},
            source="Your request",
        )


def alert_words(symbol: str, condition: Condition, level: Decimal) -> str:
    if condition == "price_above":
        return f"{symbol} is at or above {rupees(level)}"
    if condition == "price_below":
        return f"{symbol} is at or below {rupees(level)}"
    way = {"move_up": "up", "move_down": "down"}.get(condition, "up or down")
    return f"{symbol} moves {way} {percent(float(level), signed=False)} in a day"
