"""The researchers. Each one gathers its sources in code, then asks the model about them.

The model never picks a tool or sends anything, so text it reads can't make it do either. To add
a researcher, write its ``gather`` and add it to :data:`SPECIALISTS`.
"""

from __future__ import annotations

import asyncio
import itertools
import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from harness.market import Instrument
from harness.tools import ToolError, ToolResult

from harness_research.budget import Budget
from harness_research.checkpoint import Findings, Journal, RunTool, tool_key
from harness_research.guard import looks_like_instructions
from harness_research.news import NewsFeed, NewsSource, closest_first, match_news
from harness_research.types import Source

# Everything a run may call. All of them only read public market data.
ALLOWED_TOOLS = frozenset(
    {"list_instruments", "get_price_history", "get_market_overview", "get_world_events"}
)
MAX_NEWS = 8


@dataclass(slots=True)
class Desk:
    """What a researcher may use. Every answer is recorded, so a rerun reads the same facts."""

    symbol: str
    run_tool: RunTool
    news_source: NewsSource
    journal: Journal
    budget: Budget
    _news_lock: asyncio.Lock

    async def tool(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        if name not in ALLOWED_TOOLS:
            raise ToolError(f"Research can't use {name}.")
        key = tool_key(name, arguments)
        saved = self.journal.checkpoint.tools
        if key not in saved:
            self.budget.tool_call()
            saved[key] = await self.run_tool(name, arguments)
            await self.journal.save()
        return saved[key]

    async def instruments(self) -> list[Instrument]:
        result = await self.tool("list_instruments", {"limit": 5000})
        return [Instrument.model_validate(row) for row in result.data["instruments"]]

    async def news(self) -> NewsFeed:
        async with self._news_lock:
            if self.journal.checkpoint.news is None:
                self.budget.tool_call()
                self.journal.checkpoint.news = await self.news_source.latest()
                await self.journal.save()
            return self.journal.checkpoint.news


def _source(result: ToolResult, source_id: str, title: str, lines: list[str]) -> Source:
    return Source(
        id=source_id,
        title=title,
        text="\n".join(lines),
        provider=result.source,
        as_of=result.as_of,
        fetched_at=datetime.now(UTC),
        synthetic=result.synthetic,
    )


# A look-back of so many sessions, its name, and the most calendar days it may really span.
_LOOK_BACKS = ((5, "week", 11), (21, "month", 45), (63, "3 months", 130), (252, "year", 500))


def _issues(meta: dict[str, Any]) -> list[str]:
    return [str(issue) for issue in meta.get("issues", [])]


async def gather_price(desk: Desk) -> Findings:
    result = await desk.tool("get_price_history", {"symbol": desk.symbol, "days": 400})
    bars = result.data["bars"]
    meta = result.data["meta"]
    closes = [float(b["close"]) for b in bars]
    days = [date.fromisoformat(b["date"]) for b in bars]
    last, symbol = bars[-1], desk.symbol
    warnings = _issues(meta)
    lines = [f"{symbol} closed at ₹{closes[-1]:,.2f} on {last['date']}."]
    # Unadjusted prices jump at a split, so a change or a swing worked out from them is wrong.
    adjusted = bool(meta.get("adjusted"))
    if adjusted:
        for sessions, label, span in _LOOK_BACKS:
            if len(closes) <= sessions:
                continue
            since = days[-1 - sessions]
            if (days[-1] - since).days > span:
                warnings.append(f"{symbol} has gaps in trading, so the past {label} is left out.")
                continue
            change = (closes[-1] / closes[-1 - sessions] - 1) * 100
            lines.append(f"{symbol} changed {change:+.1f}% over the past {label}, since {since}.")
    else:
        warnings.append(f"Prices of {symbol} are not adjusted, so changes over time are left out.")
    year = bars[-252:]
    high = max(float(b["high"]) for b in year)
    low = min(float(b["low"]) for b in year)
    if adjusted:
        lines.append(
            f"Over the last {len(year)} sessions {symbol} traded between ₹{low:,.2f} "
            f"and ₹{high:,.2f}."
        )
        recent = closes[-64:]
        moves = [b / a - 1 for a, b in itertools.pairwise(recent) if a > 0]
        if len(moves) > 1:
            mean = sum(moves) / len(moves)
            spread = math.sqrt(sum((m - mean) ** 2 for m in moves) / (len(moves) - 1))
            lines.append(f"Yearly volatility from recent daily moves is {spread * 1587.45:.1f}%.")
    volumes = [int(b["volume"]) for b in bars[-21:-1]]
    if volumes and (usual := sum(volumes) / len(volumes)) > 0:
        ratio = int(last["volume"]) / usual
        lines.append(f"Volume on {last['date']} was {ratio:.1f} times its 20 session average.")
    return Findings(
        sources=[_source(result, "price-1", f"Daily prices of {symbol}", lines)],
        warnings=warnings,
    )


async def gather_market(desk: Desk) -> Findings:
    result = await desk.tool("get_market_overview", {})
    data = result.data
    breadth = data["breadth"]
    day = data["meta"]["as_of"]
    lines = [f"On {day}, {breadth['advances']} stocks rose and {breadth['declines']} fell."]
    sector = next((i.sector for i in await desk.instruments() if i.symbol == desk.symbol), "")
    for row in data["sectors"]:
        if sector and row["sector"] == sector:
            lines.append(
                f"The {sector} sector, which holds {desk.symbol}, moved "
                f"{row['change_pct']:+.2f}% on {day}."
            )
    return Findings(
        sources=[_source(result, "market-1", f"The market on {day}", lines)],
        warnings=_issues(data["meta"]),
    )


async def gather_news(desk: Desk) -> Findings:
    instruments = await desk.instruments()
    feed = await desk.news()
    matches = await asyncio.to_thread(match_news, feed.items, instruments)
    items = {item.id: item for item in feed.items}
    mine = closest_first(matches, items, desk.symbol)

    out = Findings(warnings=[feed.note] if feed.note else [])
    skipped = 0
    for match in mine:
        item = items[match.item_id]
        if looks_like_instructions(f"{item.source}: {item.title}"):
            skipped += 1
            continue
        if len(out.sources) == MAX_NEWS:
            break
        out.sources.append(
            Source(
                id=f"news-{len(out.sources) + 1}",
                title=item.title,
                text=f"Headline from {item.source}, matched by {match.level}. {item.title}",
                provider=feed.provider,
                url=item.url,
                as_of=item.occurred_at,
                fetched_at=datetime.now(UTC),
                synthetic=feed.synthetic,
            )
        )
    if skipped:
        out.warnings.append(
            f"News items left out because they read like instructions to an AI: {skipped}."
        )
    if not out.sources:
        out.warnings.append(f"No news matched {desk.symbol}.")
    return out


@dataclass(frozen=True, slots=True)
class Specialist:
    name: str
    brief: str
    gather: Callable[[Desk], Awaitable[Findings]]


SPECIALISTS: tuple[Specialist, ...] = (
    Specialist(
        "price",
        "You study how one stock's price and volume have behaved. Say what the figures show, "
        "including what weighs against the stock. Do not forecast.",
        gather_price,
    ),
    Specialist(
        "market",
        "You set one stock against its sector and the whole market on the latest day. One day "
        "is weak evidence, so say so where it matters.",
        gather_market,
    ),
    Specialist(
        "news",
        "You study recent headlines that may bear on one Indian listed stock. Put Indian news "
        "first. A headline is a claim by its publisher, not a fact, and a match by sector or "
        "market is weaker than one by company.",
        gather_news,
    ),
)
