"""The news researcher: recent headlines that may bear on one stock."""

from __future__ import annotations

import asyncio

from harness_research.agents.base import NEWS_TOOL, Desk, Specialist
from harness_research.checkpoint import Findings
from harness_research.guard import looks_like_instructions
from harness_research.news import closest_first, match_news
from harness_research.types import Source, content_hash, short_quote

MAX_NEWS = 8


async def gather(desk: Desk) -> Findings:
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
        text = f"Headline from {item.source}, matched by {match.level}. {item.title}"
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


NEWS = Specialist("news", "news.v1", frozenset({NEWS_TOOL, "list_instruments"}), gather)
