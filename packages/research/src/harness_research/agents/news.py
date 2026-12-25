"""The news researcher: headlines that may bear on a stock, and its company's announcements."""

from __future__ import annotations

import asyncio

from harness.tools import ToolError

from harness_research.agents.base import (
    FILINGS_TOOL,
    NEWS_TOOL,
    Desk,
    Specialist,
    issues,
    source,
)
from harness_research.checkpoint import Findings
from harness_research.guard import looks_like_instructions
from harness_research.mapping import rule_lines
from harness_research.news import closest_first, match_news
from harness_research.types import Source, content_hash, short_quote

MAX_NEWS = 8
MAX_FILINGS = 5


async def _filings(desk: Desk) -> Findings:
    """What the company itself told the exchange. That it said so is a fact; the words are its own,
    and untrusted. A failure here costs only these."""
    out = Findings()
    try:
        # A few more than are used, since some may be left out below.
        result = await desk.tool(FILINGS_TOOL, {"symbol": desk.symbol, "limit": MAX_FILINGS * 2})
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
            filing = source(result, f"filing-{len(out.sources) + 1}", line, [line])
            out.sources.append(
                filing.model_copy(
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
    out.warnings += issues(result.data["meta"])
    return out


async def gather(desk: Desk) -> Findings:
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
    # News about the market as a whole would count for every stock, so it counts for none.
    mine = sorted(
        [
            *(i for i in matched if matched[i] != "market" or i in rules),
            *(i for i in rules if i not in matched),
        ],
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
        publisher = " ".join(item.source.split())
        text = "\n".join([f"Headline from {publisher}, {how}. {title}", *rules.get(item_id, [])])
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


NEWS = Specialist(
    "news", "news.v2", frozenset({NEWS_TOOL, FILINGS_TOOL, "list_instruments"}), gather
)
