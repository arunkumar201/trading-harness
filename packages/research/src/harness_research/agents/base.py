"""What every researcher is made of. Each one has a file of its own beside this one.

A researcher gathers its sources in code and then asks the model about them. The model never picks
a tool or sends anything, so text it reads can't make it do either.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from harness.market import Instrument
from harness.tools import ToolError
from pydantic import BaseModel, Field

from harness_research.budget import Budget
from harness_research.checkpoint import Answer, Findings, Journal, News, RunTool, tool_key
from harness_research.news import NewsSource
from harness_research.types import Claim, Source, content_hash, short_quote

log = logging.getLogger("harness_research")

NEWS_TOOL = "get_world_events"
FILINGS_TOOL = "get_company_announcements"
ACCOUNTS_TOOL = "get_company_accounts"
# Everything a run may call. All of them only read public market data.
READ_TOOLS = frozenset(
    {
        "list_instruments",
        "get_price_history",
        "get_market_overview",
        NEWS_TOOL,
        FILINGS_TOOL,
        ACCOUNTS_TOOL,
    }
)


class Work(BaseModel):
    """What a researcher's model sends back. Any other field, such as a price target, is lost."""

    claims: list[Claim]
    unknown: list[str] = Field(default_factory=list)


@dataclass(slots=True)
class Desk:
    """What a researcher may use. Every answer is recorded, so a rerun reads the same facts."""

    symbol: str
    run_tool: RunTool
    news_source: NewsSource
    journal: Journal
    budget: Budget
    at: datetime
    """The moment the report is for. Nothing published later belongs in it."""
    allowed: frozenset[str] = frozenset()
    """The tools of the researcher who holds this desk."""
    locks: defaultdict[str, asyncio.Lock] = field(default_factory=lambda: defaultdict(asyncio.Lock))
    """One for each question, so two researchers who ask the same one share its answer."""

    async def tool(self, name: str, arguments: dict[str, Any]) -> Answer:
        self._check(name)
        key = tool_key(name, arguments)
        saved = self.journal.checkpoint.tools
        async with self.locks[key]:
            if key not in saved:
                self.budget.tool_call()
                result = await _asked(name, self.run_tool(name, arguments))
                saved[key] = Answer(**result.model_dump())
                await self.journal.save()
            return saved[key]

    async def instruments(self) -> list[Instrument]:
        result = await self.tool("list_instruments", {"limit": 5000})
        return [Instrument.model_validate(row) for row in result.data["instruments"]]

    async def bars(self, symbol: str) -> Answer:
        """A year of daily bars and a little more. Everyone asks for the same days."""
        return await self.tool("get_price_history", {"symbol": symbol, "days": 400})

    async def news(self) -> News:
        self._check(NEWS_TOOL)
        async with self.locks[NEWS_TOOL]:
            if self.journal.checkpoint.news is None:
                self.budget.tool_call()
                feed = await _asked(NEWS_TOOL, self.news_source.latest())
                self.journal.checkpoint.news = News(**feed.model_dump())
                await self.journal.save()
            return self.journal.checkpoint.news

    def _check(self, name: str) -> None:
        if name not in self.allowed & READ_TOOLS:
            raise ToolError(f"This researcher can't use {name}.")


async def _asked[T](name: str, answer: Awaitable[T]) -> T:
    """However a tool breaks, that is one missing answer and not the end of the run."""
    try:
        return await answer
    except ToolError:
        raise
    except Exception as error:
        log.exception("research_tool_failed", extra={"tool": name})
        raise ToolError(f"{name} did not answer.") from error


@dataclass(frozen=True, slots=True)
class Specialist:
    name: str
    prompt: str
    """Its job: the name and version of a text file in ``prompts``, such as ``price.v1``."""
    tools: frozenset[str]
    gather: Callable[[Desk], Awaitable[Findings]]
    max_claims: int = 5
    max_seconds: float = 60.0


def source(result: Answer, source_id: str, title: str, lines: list[str]) -> Source:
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


def issues(meta: dict[str, Any]) -> list[str]:
    return [str(issue) for issue in meta.get("issues", [])]
