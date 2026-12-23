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
from datetime import date
from typing import Any

from harness.market import Instrument
from harness.tools import ToolError

from harness_research.budget import Budget
from harness_research.checkpoint import Answer, Findings, Journal, News, RunTool, tool_key
from harness_research.guard import looks_like_instructions
from harness_research.mapping import rule_lines
from harness_research.news import NewsSource, closest_first, match_news
from harness_research.types import Source, content_hash, short_quote

# Everything a run may call. All of them only read public market data.
ALLOWED_TOOLS = frozenset(
    {
        "list_instruments",
        "get_price_history",
        "get_market_overview",
        "get_world_events",
        "get_company_announcements",
    }
)
MAX_NEWS = 8
MAX_FILINGS = 5


@dataclass(slots=True)
class Desk:
    """What a researcher may use. Every answer is recorded, so a rerun reads the same facts."""

    symbol: str
    run_tool: RunTool
    news_source: NewsSource
    journal: Journal
    budget: Budget
    _news_lock: asyncio.Lock

    async def tool(self, name: str, arguments: dict[str, Any]) -> Answer:
        if name not in ALLOWED_TOOLS:
            raise ToolError(f"Research can't use {name}.")
        key = tool_key(name, arguments)
        saved = self.journal.checkpoint.tools
        if key not in saved:
            self.budget.tool_call()
            result = await self.run_tool(name, arguments)
            saved[key] = Answer(**result.model_dump())
            await self.journal.save()
        return saved[key]

    async def instruments(self) -> list[Instrument]:
        result = await self.tool("list_instruments", {"limit": 5000})
        return [Instrument.model_validate(row) for row in result.data["instruments"]]

    async def news(self) -> News:
        async with self._news_lock:
            if self.journal.checkpoint.news is None:
                self.budget.tool_call()
                feed = await self.news_source.latest()
                self.journal.checkpoint.news = News(**feed.model_dump())
                await self.journal.save()
            return self.journal.checkpoint.news


def _source(result: Answer, source_id: str, title: str, lines: list[str]) -> Source:
    text = "\n".join(lines)
    return Source(
        id=source_id,
        title=title,
        text=text,
        quote=short_quote(text),
        content_sha256=content_hash(text),
        provider=result.source,
        as_of=result.as_of,
        available_at=result.available_at,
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


async def _filings(desk: Desk) -> Findings:
    """What the company itself told the exchange. That it said so is a fact; the words are its own,
    and untrusted. A failure here costs only these."""
    out = Findings()
    try:
        # A few more than are used, since some may be left out below.
        result = await desk.tool(
            "get_company_announcements", {"symbol": desk.symbol, "limit": MAX_FILINGS * 2}
        )
    except ToolError as error:
        out.warnings.append(f"Company announcements are missing. {error}")
        return out
    skipped = 0
    for row in result.data["announcements"]:
        said = f"{row['category']}: {row['subject']}" if row["category"] else row["subject"]
        if looks_like_instructions(said):
            skipped += 1
        elif len(out.sources) < MAX_FILINGS:
            line = f"{desk.symbol} told the exchange on {row['date']}: {said}"
            source = _source(result, f"filing-{len(out.sources) + 1}", line, [line])
            out.sources.append(
                source.model_copy(
                    update={
                        "title": said,
                        "quote": short_quote(row["subject"]),
                        "url": row["attachment"],
                        "as_of": row["date"],
                    }
                )
            )
    if skipped:
        out.warnings.append(
            "Company announcements left out because they read like instructions to an AI: "
            f"{skipped}."
        )
    out.warnings += _issues(result.data["meta"])
    return out


async def gather_news(desk: Desk) -> Findings:
    filings = await _filings(desk)
    try:
        out = await _headlines(desk)
    except ToolError as error:
        if not filings.sources:
            raise
        out = Findings(warnings=[f"News is missing. {error}"])
    # The company's own words come first, ahead of what others wrote about it.
    out.sources = filings.sources + out.sources
    out.warnings = filings.warnings + out.warnings
    return out


async def _headlines(desk: Desk) -> Findings:
    instruments = await desk.instruments()
    feed = await desk.news()
    matches = await asyncio.to_thread(match_news, feed.items, instruments)
    items = {item.id: item for item in feed.items}
    matched = {m.item_id: m.level for m in closest_first(matches, items, desk.symbol)}
    stock = next((i for i in instruments if i.symbol == desk.symbol), None)
    rules = await asyncio.to_thread(rule_lines, list(items.values()), stock) if stock else {}
    # News of the company itself, then what a rule links to it, then its sector and market.
    mine = sorted(
        [*matched, *(i for i in rules if i not in matched)],
        key=lambda i: 0 if matched.get(i) == "company" else 1 if i in rules else 2,
    )

    out = Findings(warnings=[feed.note] if feed.note else [])
    skipped = 0
    for item_id in mine:
        item = items[item_id]
        if looks_like_instructions(f"{item.source}: {item.title}"):
            skipped += 1
            continue
        if len(out.sources) == MAX_NEWS:
            break
        how = f"matched by {matched[item_id]}" if item_id in matched else "linked by a rule"
        title = " ".join(item.title.split())  # a line below the first is a rule, never a title
        source = " ".join(item.source.split())
        text = "\n".join([f"Headline from {source}, {how}. {title}", *rules.get(item_id, [])])
        out.sources.append(
            Source(
                id=f"news-{len(out.sources) + 1}",
                title=item.title,
                text=text,
                quote=short_quote(item.title),
                content_sha256=content_hash(text),
                provider=feed.provider,
                url=item.url,
                as_of=item.occurred_at,
                available_at=feed.available_at,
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
        "You study recent headlines and company announcements that may bear on one Indian "
        "listed stock. An announcement shows what the company told the exchange on that day, not "
        "that it is true, so write it that way. Put Indian news first. A headline is a claim by "
        "its publisher, not a fact, and a match by sector or market is weaker than one by "
        "company. A rule-based link says how such news could bear on the stock. Cite its "
        "headline, say could, and never call it a forecast.",
        gather_news,
    ),
)
