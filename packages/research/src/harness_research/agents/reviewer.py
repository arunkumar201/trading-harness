"""The reviewer: argues against the others' claims. It can lower or drop one, never add one.

It uses no tools. It sees the claims and their sources, not who wrote a claim, how sure they were
or what else they said.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from harness_research.guard import gives_advice, looks_like_instructions, strip_links
from harness_research.types import Confidence, ReportClaim, lowest

PROMPT = "reviewer.v1"


class Verdict(BaseModel):
    claim: int
    verdict: Literal["supported", "opinion", "unsupported"]
    reason: str = ""
    confidence: Confidence = "high"  # unsaid changes nothing: it can only lower


class Verdicts(BaseModel):
    verdicts: list[Verdict]


def not_reviewed(claim: ReportClaim) -> ReportClaim:
    return claim.model_copy(update={"opinion": True, "note": "Not reviewed.", "confidence": "low"})


def judge(claims: list[ReportClaim], verdicts: Verdicts) -> tuple[list[ReportClaim], list[str]]:
    """The claims that stand after the review, and a sentence for each one that doesn't."""
    strictness = {"supported": 0, "opinion": 1, "unsupported": 2}
    by_number: dict[int, Verdict] = {}
    for given in sorted(verdicts.verdicts, key=lambda v: strictness[v.verdict]):
        by_number[given.claim] = given  # the strictest verdict on a claim is the one that stands
    kept, removed = [], []
    for number, claim in enumerate(claims, 1):
        verdict = by_number.get(number)
        if verdict is None:
            kept.append(not_reviewed(claim))
        elif verdict.verdict == "unsupported":
            removed.append(f"The reviewer rejected it: {claim.text}")
        else:
            opinion = verdict.verdict == "opinion"
            reason = verdict.reason
            quiet = not opinion or looks_like_instructions(reason) or gives_advice(reason)
            changes = {
                "opinion": opinion,
                "note": None if quiet else strip_links(reason)[:200],
                "confidence": lowest(
                    claim.confidence, verdict.confidence, "medium" if opinion else "high"
                ),
            }
            kept.append(claim.model_copy(update=changes))
    return kept, removed
