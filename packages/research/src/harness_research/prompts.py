"""What the model is told. Sources are fenced by a marker that their own text can't guess.

The words are in ``agents/prompts``, one file for each version. A changed prompt is a new file.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Sequence
from pathlib import Path
from string import Template

from harness_research.agents import reviewer
from harness_research.types import Claim, Point, ReportClaim, Source

_FILES = Path(__file__).parent / "agents" / "prompts"
RULES = "rules.v1"
RESEARCH = "research.v1"
REVIEWER = reviewer.PROMPT
BULL = "bull.v1"
BEAR = "bear.v1"
DEBATE = "debate.v1"
RISK_REVIEW = "risk_review.v1"


def _filled(name: str, **values: object) -> str:
    text = (_FILES / f"{name}.txt").read_text(encoding="utf-8").strip()
    return Template(text).substitute(values)


def _fenced(sources: Sequence[Source]) -> str:
    return _fence(
        [
            {"id": s.id, "title": s.title, "as_of": s.as_of, "provider": s.provider, "text": s.text}
            for s in sources
        ]
    )


def _fence(rows: Sequence[dict[str, object]]) -> str:
    marker = secrets.token_hex(8)
    body = "\n".join(json.dumps(row, ensure_ascii=False) for row in rows)
    return f"BEGIN DATA {marker}\n{body}\nEND DATA {marker}"


def research_prompt(
    job: str, max_claims: int, symbol: str, question: str, sources: Sequence[Source]
) -> tuple[str, str]:
    """``job`` is the researcher's own prompt file."""
    asked = f"\nThe person asked: {json.dumps(question)}" if question else ""
    return (
        _filled(RESEARCH, brief=_filled(job), rules=_filled(RULES), max_claims=max_claims),
        f"Stock: {symbol}{asked}\n{_fenced(sources)}",
    )


def review_prompt(claims: Sequence[Claim], sources: Sequence[Source]) -> tuple[str, str]:
    """Claims and evidence only: who made a claim and how sure they were would sway the review."""
    numbered = "\n".join(
        json.dumps(
            {"claim": n, "text": c.text, "side": c.side, "sources": c.sources}, ensure_ascii=False
        )
        for n, c in enumerate(claims, 1)
    )
    return (
        _filled(REVIEWER, rules=_filled(RULES)),
        f"Claims:\n{numbered}\n{_fenced(sources)}",
    )


def _argued(claims: Sequence[ReportClaim], points: Sequence[Point]) -> list[dict[str, object]]:
    """Claims and points are a model's words about outside text, so they are fenced as well."""
    rows: list[dict[str, object]] = [
        {
            "claim": n,
            "text": c.text,
            "side": c.side,
            "proven": not c.opinion,
            "confidence": c.confidence,
        }
        for n, c in enumerate(claims, 1)
    ]
    rows += [
        {"point": p.id, "side": p.side, "text": p.text, "claims": p.claims, "answers": p.answers}
        for p in points
    ]
    return rows


def debate_prompt(
    job: str,
    max_points: int,
    symbol: str,
    claims: Sequence[ReportClaim],
    points: Sequence[Point],
) -> tuple[str, str]:
    """``job`` is the bull's or the bear's own prompt file."""
    return (
        _filled(DEBATE, brief=_filled(job), rules=_filled(RULES), max_points=max_points),
        f"Stock: {symbol}\n{_fence(_argued(claims, points))}",
    )


def risk_review_prompt(
    max_lines: int,
    symbol: str,
    claims: Sequence[ReportClaim],
    points: Sequence[Point],
    sources: Sequence[Source],
) -> tuple[str, str]:
    rows = _argued(claims, points)
    rows += [{"source": s.id, "title": s.title, "text": s.text} for s in sources]
    return (
        _filled(RISK_REVIEW, rules=_filled(RULES), max_lines=max_lines),
        f"Stock: {symbol}\n{_fence(rows)}",
    )
