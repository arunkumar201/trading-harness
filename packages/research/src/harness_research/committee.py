"""The committee: a bull and a bear argue over the checked claims, then a risk review weighs them.

They get no tool and no new fact. Each point cites claims that stand after the review, and its
figures must be in the sources of those claims. The words never say buy or sell. The balance of the
evidence is the risk reviewer's word, held back by code where the claims don't bear it out.
"""

from __future__ import annotations

import itertools
import statistics
from collections.abc import Awaitable, Callable, Sequence
from typing import Literal

from pydantic import BaseModel, Field

from harness_research.agents.base import Desk, source
from harness_research.budget import LimitReached
from harness_research.checkpoint import tool_key
from harness_research.claims import check_claims
from harness_research.model import parse_json
from harness_research.prompts import (
    BEAR,
    BULL,
    RISK_REVIEW,
    RULES,
    debate_prompt,
    risk_review_prompt,
)
from harness_research.types import Balance, Cited, Claim, Debate, Point, ReportClaim, Source

MAX_POINTS = 4
MAX_LINES = 4
Say = Callable[[str, str], Awaitable[str]]
"""Asks the model. The orchestrator's own way in, with its limits and its count of the cost."""


class _Said(BaseModel):
    text: str = Field(min_length=1, max_length=600)
    claims: list[int] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    answers: str | None = None


class Turn(BaseModel):
    points: list[_Said]


class RiskWords(BaseModel):
    risks: list[_Said] = Field(default_factory=list)
    unsettled: list[_Said] = Field(default_factory=list)
    invalidation: list[_Said] = Field(default_factory=list)
    balance: str = ""


class Committee:
    """One debate, on the claims and sources that the review left."""

    def __init__(
        self, desk: Desk, claims: Sequence[ReportClaim], sources: dict[str, Source], say: Say
    ) -> None:
        self._desk = desk
        self._claims = claims
        self._sources = sources
        self._say = say
        checkpoint = desk.journal.checkpoint
        checkpoint.debate = checkpoint.debate or Debate()
        self._debate = checkpoint.debate

    async def turn(self, name: Literal["bull", "bear"], number: int) -> None:
        """One side speaks. It sees what was said before it."""
        prompt = BULL if name == "bull" else BEAR
        side: Literal["for", "against"] = "for" if name == "bull" else "against"
        system, asked = debate_prompt(
            prompt, MAX_POINTS, self._desk.symbol, self._claims, self._debate.points
        )
        said = parse_json(await self._say(system, asked), Turn)
        others = {p.id for p in self._debate.points if p.side != side}
        before = sum(p.side == side for p in self._debate.points)
        kept = [(one, self._checked(one)) for one in said.points[:MAX_POINTS]]
        self._debate.points += [
            Point(
                **cited.model_dump(),
                id=f"{name}-{before + place}",
                side=side,
                round=number,
                answers=one.answers if one.answers in others else None,
            )
            for place, (one, cited) in enumerate(((o, c) for o, c in kept if c), 1)
        ]
        self._debate.prompts = sorted({*self._debate.prompts, prompt, RULES})

    async def risk_review(self) -> None:
        if (moves := _moves(self._desk)) is not None:
            self._debate.sources = [moves]
            self._sources[moves.id] = moves
        system, asked = risk_review_prompt(
            MAX_LINES, self._desk.symbol, self._claims, self._debate.points, self._debate.sources
        )
        words = parse_json(await self._say(system, asked), RiskWords)
        self._debate.risks = self._lines(words.risks)
        self._debate.unsettled = self._lines(words.unsettled)
        self._debate.invalidation = self._lines(words.invalidation)
        self._debate.balance = balance(words.balance, self._claims)
        self._debate.prompts = sorted({*self._debate.prompts, RISK_REVIEW, RULES})

    def _lines(self, said: Sequence[_Said]) -> list[Cited]:
        return [cited for one in said[:MAX_LINES] if (cited := self._checked(one))]

    def _checked(self, said: _Said) -> Cited | None:
        """The same checks as for a claim: a source, true figures, no advice and no orders."""
        numbers = [n for n in dict.fromkeys(said.claims) if 1 <= n <= len(self._claims)]
        own = {s.id for s in self._debate.sources}  # only the figures of the risk review
        cited = [i for i in said.sources if i in own]
        cited += [i for n in numbers for i in self._claims[n - 1].sources]
        kept, removed = check_claims([Claim(text=said.text, sources=cited)], self._sources)
        self._debate.removed += removed
        if not kept:
            return None
        return Cited(text=kept[0].text, claims=numbers, sources=kept[0].sources)


def balance(said: str, claims: Sequence[ReportClaim]) -> Balance:
    """The reviewer's word, unless too little is proven to lean that way."""
    proven = [c.side for c in claims if not c.opinion]
    if len(proven) < 2:
        return "too_little"
    if said == "leans_for" and "for" in proven:
        return "leans_for"
    if said == "leans_against" and "against" in proven:
        return "leans_against"
    return "too_little" if said == "too_little" else "mixed"


def _moves(desk: Desk) -> Source | None:
    """How much the price moves, from the year of closes that the researchers already read."""
    key = tool_key("get_price_history", {"symbol": desk.symbol, "days": 400})
    answer = desk.journal.checkpoint.tools.get(key)
    if answer is None or not answer.data["meta"].get("adjusted"):
        return None
    closes = [float(bar["close"]) for bar in answer.data["bars"][-252:]]
    moves = [now / was - 1 for was, now in itertools.pairwise(closes) if was]
    if len(moves) < 20:
        return None
    daily = statistics.stdev(moves)
    lines = [
        f"A usual daily move of {desk.symbol} was {daily * 100:.1f}% over the last {len(moves)} "
        "sessions.",
        f"That is a volatility of {daily * 252**0.5 * 100:.1f}% a year.",
    ]
    return source(answer, "risk-2", f"How much {desk.symbol} moves", lines)


async def hold_debate(
    desk: Desk,
    claims: Sequence[ReportClaim],
    sources: dict[str, Source],
    say: Say,
    rounds: int,
    broken: tuple[type[Exception], ...],
) -> None:
    """Every turn that is not over yet. The first one that fails ends the debate."""
    committee = Committee(desk, claims, sources, say)
    debate = desk.journal.checkpoint.debate
    assert debate is not None  # noqa: S101 (Committee just made it)
    turns: list[tuple[str, int]] = [
        (name, number) for number in range(1, rounds + 1) for name in ("bull", "bear")
    ]
    for name, number in [*turns, ("risk_review", 1)]:
        if debate.failed:
            return
        if f"{name}-{number}" in debate.turns:
            continue
        await desk.journal.step(name, "working")
        try:
            if name == "risk_review":
                await committee.risk_review()
            else:
                await committee.turn("bull" if name == "bull" else "bear", number)
        except LimitReached as limit:
            debate.failed = f"It stopped at {limit}."
        except ValueError:
            debate.failed = "The AI model's reply could not be read."
        except broken:
            debate.failed = "The AI model could not be reached."
        else:
            debate.turns.append(f"{name}-{number}")
        await desk.journal.save()
        if debate.failed:
            await desk.journal.step(name, "failed", debate.failed)
        else:
            await desk.journal.step(name, "done", _heard(debate, name))


def _heard(debate: Debate, name: str) -> str:
    if name == "risk_review":
        return ""
    count = sum(p.side == ("for" if name == "bull" else "against") for p in debate.points)
    return f"{count} point{'' if count == 1 else 's'}"
