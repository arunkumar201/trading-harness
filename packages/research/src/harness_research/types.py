"""The shapes that are stored and shown: requests, sources, claims, reports and limits."""

from __future__ import annotations

import hashlib
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import AliasChoices, AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field

_MAX_QUOTE = 200

Depth = Literal["standard", "committee"]
"""``committee`` adds a debate and a risk review to the standard research."""


class RunRequest(BaseModel):
    """What to research."""

    model_config = ConfigDict(frozen=True)

    symbol: str = Field(min_length=1, max_length=32)
    question: str = Field(default="", max_length=300)
    depth: Depth = "standard"


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def finished(self) -> bool:
        return self in (RunStatus.DONE, RunStatus.FAILED, RunStatus.CANCELLED)


def content_hash(text: str) -> str:
    """SHA-256 of ``text`` as the store keeps it, which is without NUL characters."""
    return hashlib.sha256(text.replace("\0", "").encode("utf-8", "surrogatepass")).hexdigest()


def short_quote(text: str) -> str:
    """The start of ``text``, cut between words so that a figure is never cut in half."""
    if len(text) <= _MAX_QUOTE:
        return text
    return text[: _MAX_QUOTE + 1].rsplit(maxsplit=1)[0][:_MAX_QUOTE]


class Source(BaseModel):
    """One stored thing a claim can point to: a price summary, a news item and so on.

    ``text`` is untrusted: it may have come from the open web. So are ``title`` and ``quote``.
    """

    id: str
    title: str
    text: str
    provider: str
    url: str | None = None
    as_of: str | None = None
    available_at: AwareDatetime = Field(
        validation_alias=AliasChoices("available_at", "fetched_at")  # reports stored earlier
    )
    """When this app first had it. ``as_of`` is only what the publisher says."""
    quote: str = ""
    """Its own words, copied and short. Empty in reports stored before quotes were kept."""
    content_sha256: str | None = None
    synthetic: bool = False

    @property
    def changed(self) -> bool:
        """Whether ``text`` is no longer what was read. Unknown counts as unchanged."""
        return self.content_sha256 not in (None, content_hash(self.text))


# A model may write any word or number here. One that isn't on the list gets the cautious reading.
Confidence = Annotated[
    Literal["high", "medium", "low"],
    BeforeValidator(lambda v: v if v in ("high", "medium", "low") else "low"),
]
Side = Annotated[
    Literal["for", "against", "neutral"],
    BeforeValidator(lambda v: v if v in ("for", "against", "neutral") else "neutral"),
]


def lowest(*given: Confidence) -> Confidence:
    """The least sure of them. Nothing in a run ever raises a confidence."""
    return max(given, key=("high", "medium", "low").index)


class Claim(BaseModel):
    """One statement a researcher made and the ids of the sources behind it.

    ``side`` is whether it speaks for the stock or against it.
    """

    text: str = Field(min_length=1, max_length=600)
    sources: list[str] = Field(default_factory=list)
    side: Side = "neutral"
    confidence: Confidence = "low"


class ReportClaim(Claim):
    """A claim that survived the checks. ``opinion`` is one the sources don't prove."""

    agent: str
    opinion: bool = False
    note: str | None = None


class Cited(BaseModel):
    """One sentence and what it rests on. ``claims`` are places in the report's claims, from 1."""

    text: str
    claims: list[int] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)


class Point(Cited):
    """What the bull or the bear said."""

    id: str
    side: Literal["for", "against"]
    round: int
    answers: str | None = None
    """The id of the other side's point that this one replies to."""


Balance = Literal["leans_for", "leans_against", "mixed", "too_little"]


class Debate(BaseModel):
    """The committee's part of a report. It weighs the evidence and never says buy or sell."""

    points: list[Point] = Field(default_factory=list)
    risks: list[Cited] = Field(default_factory=list)
    unsettled: list[Cited] = Field(default_factory=list)
    """What the two sides could not settle."""
    invalidation: list[Cited] = Field(default_factory=list)
    """What would change this view."""
    balance: Balance | None = None
    """Which way the evidence leans. None when the risk review did not finish."""
    sources: list[Source] = Field(default_factory=list)
    """Figures that code worked out for the risk review."""
    removed: list[str] = Field(default_factory=list)
    prompts: list[str] = Field(default_factory=list)
    turns: list[str] = Field(default_factory=list)
    """The parts that are over, so that a restarted run repeats none."""
    failed: str | None = None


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
    prompts: list[str] = Field(default_factory=list)
    """The prompt files that were used, with their versions."""
    unknown: list[str] = Field(default_factory=list)
    """What matters here and could not be read from the sources."""
    depth: Depth = "standard"
    debate: Debate | None = None
    points_to_weigh: list[str] = Field(default_factory=list)
    """The end of the report. It leaves the decision to the person."""


class RunRecord(BaseModel):
    """A run as the store holds it. ``state`` is the checkpoint."""

    id: str
    request: RunRequest
    status: RunStatus
    state: dict[str, Any] = Field(default_factory=dict)
    report: Report | None = None
    error: str | None = None
    owner: str | None = None
    requested_by: str = ""
    attempts: int = 0
    cancel_requested: bool = False
    created_at: datetime
    updated_at: datetime
    organisation_id: str = "default"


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


class RunRules(BaseModel):
    """What a run of one depth may use, and how many of them there may be."""

    model_config = ConfigDict(frozen=True)

    limits: Limits = Field(default_factory=Limits)
    rounds: int = Field(default=1, ge=1, le=2)
    """Of the debate."""
    max_active: int = 3
    """For one person."""
    max_per_day: int = 20
    """For one person."""
    max_active_all: int | None = None
    """For everybody together."""


StepState = Literal["working", "done", "failed"]


class StepEvent(BaseModel):
    """One line of a run's timeline. ``step`` is a researcher, ``review``, ``bull``, ``bear`` or
    ``risk_review``. The newest event of a step says how it is."""

    id: int
    step: str
    state: StepState
    detail: str = ""
    at: AwareDatetime


Heartbeat = Literal["ok", "cancel", "lost"]
