"""What a run has done so far. It is saved after every step, so a restart repeats nothing."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from harness.tools import ToolResult
from pydantic import AwareDatetime, BaseModel, Field

from harness_research.news import NewsFeed
from harness_research.types import Claim, Debate, ReportClaim, Source, StepState, Usage

RunTool = Callable[[str, dict[str, Any]], Awaitable[ToolResult]]
Save = Callable[[dict[str, Any]], Awaitable[None]]
Tell = Callable[[str, StepState, str], Awaitable[None]]


async def _nobody(step: str, state: StepState, detail: str) -> None:
    """For a run whose steps nobody follows."""


class _Arrived(BaseModel):
    """When an answer came, so a resumed run doesn't date old facts as new.

    One saved before this time was kept gets the time it is read: too late, never too early.
    """

    available_at: AwareDatetime = Field(default_factory=lambda: datetime.now(UTC))


class Answer(_Arrived, ToolResult):
    pass


class News(_Arrived, NewsFeed):
    pass


class Findings(BaseModel):
    """One researcher's work."""

    sources: list[Source] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    unknown: list[str] = Field(default_factory=list)
    prompts: list[str] = Field(default_factory=list)
    failed: str | None = None


class Review(BaseModel):
    claims: list[ReportClaim]
    removed: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    prompts: list[str] = Field(default_factory=list)


class Checkpoint(BaseModel):
    tools: dict[str, Answer] = Field(default_factory=dict)
    news: News | None = None
    findings: dict[str, Findings] = Field(default_factory=dict)
    skip: list[str] = Field(default_factory=list)
    """Researchers the person left out."""
    review: Review | None = None
    debate: Debate | None = None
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

    def __init__(self, checkpoint: Checkpoint, save: Save, tell: Tell = _nobody) -> None:
        self.checkpoint = checkpoint
        self._save = save
        self._tell = tell
        self._lock = asyncio.Lock()
        self._before = checkpoint.elapsed_seconds
        self._started = time.monotonic()

    async def save(self) -> None:
        async with self._lock:
            self.checkpoint.elapsed_seconds = self._before + time.monotonic() - self._started
            await self._save(self.checkpoint.model_dump(mode="json"))

    async def step(self, name: str, state: StepState, detail: str = "") -> None:
        """Add a line to the run's timeline, for whoever watches it."""
        async with self._lock:
            await self._tell(name, state, detail)


def tool_key(name: str, arguments: dict[str, Any]) -> str:
    return f"{name} {json.dumps(arguments, sort_keys=True)}"
