"""What a run has done so far. It is saved after every step, so a restart repeats nothing."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any

from harness.tools import ToolResult
from pydantic import BaseModel, Field

from harness_research.news import NewsFeed
from harness_research.types import Claim, ReportClaim, Source, Usage

RunTool = Callable[[str, dict[str, Any]], Awaitable[ToolResult]]
Save = Callable[[dict[str, Any]], Awaitable[None]]


class Findings(BaseModel):
    """One researcher's work."""

    sources: list[Source] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    failed: str | None = None


class Review(BaseModel):
    claims: list[ReportClaim]
    removed: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class Checkpoint(BaseModel):
    tools: dict[str, ToolResult] = Field(default_factory=dict)
    news: NewsFeed | None = None
    findings: dict[str, Findings] = Field(default_factory=dict)
    review: Review | None = None
    usage: Usage = Field(default_factory=Usage)
    elapsed_seconds: float = 0.0
    model: str = ""
    trace_id: str = ""  # of the request that queued the run


class LostRun(Exception):
    """Another worker owns the run now, so this one must write nothing more."""


class Journal:
    """The checkpoint and the way to save it. Saves happen one at a time.

    Each save adds the time spent so far, so a run's time limit holds across restarts.
    """

    def __init__(self, checkpoint: Checkpoint, save: Save) -> None:
        self.checkpoint = checkpoint
        self._save = save
        self._lock = asyncio.Lock()
        self._before = checkpoint.elapsed_seconds
        self._started = time.monotonic()

    async def save(self) -> None:
        async with self._lock:
            self.checkpoint.elapsed_seconds = self._before + time.monotonic() - self._started
            await self._save(self.checkpoint.model_dump(mode="json"))


def tool_key(name: str, arguments: dict[str, Any]) -> str:
    return f"{name} {json.dumps(arguments, sort_keys=True)}"
