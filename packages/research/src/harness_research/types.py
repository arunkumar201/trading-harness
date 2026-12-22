"""The shapes that are stored and shown: requests, sources, claims, reports and limits."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class RunRequest(BaseModel):
    """What to research."""

    model_config = ConfigDict(frozen=True)

    symbol: str = Field(min_length=1, max_length=32)
    question: str = Field(default="", max_length=300)


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def finished(self) -> bool:
        return self in (RunStatus.DONE, RunStatus.FAILED, RunStatus.CANCELLED)


class Source(BaseModel):
    """One stored thing a claim can point to: a price summary, a news item and so on.

    ``text`` is untrusted: it may have come from the open web.
    """

    id: str
    title: str
    text: str
    provider: str
    url: str | None = None
    as_of: str | None = None
    fetched_at: datetime
    synthetic: bool = False


class Claim(BaseModel):
    """One statement a researcher made and the ids of the sources behind it."""

    text: str = Field(min_length=1, max_length=600)
    sources: list[str] = Field(default_factory=list)


class ReportClaim(Claim):
    """A claim that survived the checks. ``opinion`` is one the sources don't prove."""

    agent: str
    opinion: bool = False
    note: str | None = None


class Usage(BaseModel):
    model_calls: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


class Report(BaseModel):
    """Research on one stock. Every claim lists at least one of ``sources``."""

    run_id: str
    symbol: str
    question: str
    created_at: datetime
    model: str
    claims: list[ReportClaim]
    sources: list[Source]
    removed: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    synthetic: bool = False
    usage: Usage


class RunRecord(BaseModel):
    """A run as the store holds it. ``state`` is the checkpoint."""

    id: str
    request: RunRequest
    status: RunStatus
    state: dict[str, Any] = Field(default_factory=dict)
    report: Report | None = None
    error: str | None = None
    owner: str | None = None
    attempts: int = 0
    cancel_requested: bool = False
    created_at: datetime
    updated_at: datetime


class Limits(BaseModel):
    """The most one run may use. The prices are assumed ceilings: set the model's real ones."""

    model_config = ConfigDict(frozen=True)

    max_tokens: int = Field(default=60_000, ge=1)
    max_cost_usd: float = Field(default=0.25, gt=0)
    max_steps: int = Field(default=24, ge=1)
    max_seconds: float = Field(default=180.0, gt=0)
    max_output_tokens: int = Field(default=1500, ge=1)
    input_usd_per_million: float = Field(default=2.0, ge=0)
    output_usd_per_million: float = Field(default=12.0, ge=0)


Heartbeat = Literal["ok", "cancel", "lost"]
