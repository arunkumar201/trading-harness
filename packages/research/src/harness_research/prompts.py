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
from harness_research.types import Claim, Source

_FILES = Path(__file__).parent / "agents" / "prompts"
RULES = "rules.v1"
RESEARCH = "research.v1"
REVIEWER = reviewer.PROMPT


def _filled(name: str, **values: object) -> str:
    text = (_FILES / f"{name}.txt").read_text(encoding="utf-8").strip()
    return Template(text).substitute(values)


def _fenced(sources: Sequence[Source]) -> str:
    marker = secrets.token_hex(8)
    rows = [
        {"id": s.id, "title": s.title, "as_of": s.as_of, "provider": s.provider, "text": s.text}
        for s in sources
    ]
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
