"""The screener as a tool for the chat. The model only picks filters, and code finds the stocks.

The web app shows the filters on a card and opens them in the screener, where a person can change
and save them.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Sequence

from harness.market import MarketDataProvider
from harness.screener import ScreenerRow, ScreenFilters, screen, screener
from harness.sectors import sector_key
from harness.tools import Health, Tool, ToolError, ToolResult

_ROWS_SHOWN = 10
_NAMES_SAID = 5


class ScreenConnector:
    name = "screener"
    title = "Screener"

    def __init__(self, provider: MarketDataProvider) -> None:
        self._provider = provider

    def tools(self) -> Iterable[Tool]:
        return (
            Tool(
                name="screen_stocks",
                description="Find the stocks that match filters, from the figures of the newest "
                "finished session. Use it when the person describes the stocks they want, such as "
                "bank stocks near a 52-week high with rising volume. Fill in only filters that "
                "their words ask for, and say which part of the request no filter covers. The app "
                "shows the filters on a card that opens them in the screener. The result also has "
                "what foreign (FII) and Indian (DII) institutions bought less what they sold in "
                "the whole market that day, in crore rupees, or null when none is loaded.",
                input_model=ScreenFilters,
                handler=self._screen,
            ),
        )

    async def status(self) -> tuple[Health, str]:
        try:
            meta = await asyncio.to_thread(self._provider.meta)
        except ToolError as error:
            return Health.NOT_CONFIGURED, str(error)
        return Health.OK, f"{meta.source}, up to {meta.as_of}."

    async def _screen(self, asked: ScreenFilters) -> ToolResult:
        if not asked.labels:
            raise ToolError("Choose at least one filter.")
        return await asyncio.to_thread(self._find, asked)

    def _find(self, asked: ScreenFilters) -> ToolResult:
        everything = screener(self._provider, limit=len(self._provider.instruments()))
        rows, meta = everything.rows, everything.meta
        if asked.sector:
            asked = asked.model_copy(update={"sector": _sector(asked.sector, rows)})
        found, sort = screen(rows, asked)
        names = ", ".join(row.symbol for row in found[:_NAMES_SAID])
        more = f" and {len(found) - _NAMES_SAID} more" if len(found) > _NAMES_SAID else ""
        summary = (
            f"{len(found)} of {everything.total} stocks match at the close of {meta.as_of}"
            f"{f': {names}{more}' if found else ''}. Filters: {'; '.join(asked.labels)}."
        )
        if "high_delivery" in asked.presets and all(row.delivery_pct is None for row in rows):
            summary += " No delivery share is loaded, so that filter matches no stock."
        return ToolResult(
            summary=summary,
            data={
                "filters": asked.model_dump(mode="json"),
                "sort": sort.model_dump(),
                "matches": len(found),
                "rows": [row.model_dump(mode="json") for row in found[:_ROWS_SHOWN]],
                **everything.model_dump(mode="json", exclude={"rows"}),
            },
            source=meta.source,
            as_of=meta.as_of.isoformat() if meta.as_of else None,
            synthetic=meta.synthetic,
        )


def _sector(asked: str, rows: Sequence[ScreenerRow]) -> str:
    """The sector as the prices write it, because the screener's list has it that way."""
    known = sorted({row.sector for row in rows if row.sector.strip()})
    plain, key = asked.strip().lower(), sector_key(asked)
    same = [s for s in known if s.lower() == plain] or [s for s in known if sector_key(s) == key]
    if same:
        return same[0]
    if known:
        raise ToolError(f"No sector here is called {asked.strip()}. Choose of {', '.join(known)}.")
    raise ToolError("The prices here don't say which sector a stock is in.")
