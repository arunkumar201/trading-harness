"""What a research run would do, shown for the person to approve before it starts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from harness_research.types import Limits


@dataclass(frozen=True, slots=True)
class _Step:
    title: str
    does: str
    sources: tuple[str, ...]
    gap: str = ""


# By researcher name. Those in ``ALWAYS`` can't be left out: a report needs both sides.
_STEPS = {
    "price": _Step("Price", "How the price and volume behaved", ("Daily prices",)),
    "market": _Step("Market", "The stock against its sector and the market", ("Market overview",)),
    "company": _Step(
        "Company",
        "The stock beside its peers",
        ("Stock list", "Daily prices of peers"),
        "No company accounts: results, debt and ownership are not read.",
    ),
    "news": _Step(
        "News",
        "Company announcements and related headlines",
        ("Exchange announcements", "News headlines"),
        "Headlines are not checked facts.",
    ),
    "risk": _Step("Risk", "What weighs against it: falls and weak spells", ("Daily prices",)),
}
ALWAYS = frozenset({"price", "risk"})


def research_plan(
    names: tuple[str, ...], limits: Limits, *, has_model: bool, sample_news: bool
) -> dict[str, Any]:
    steps = [
        {
            "name": name,
            "title": step.title,
            "does": step.does,
            "sources": list(step.sources),
            "optional": name not in ALWAYS,
        }
        for name in names
        if (step := _STEPS.get(name))
    ]
    gaps = [step.gap for name in names if (step := _STEPS.get(name)) and step.gap]
    if sample_news:
        gaps.append("No news service is connected, so the headlines are made-up samples.")
    if not has_model:
        gaps.append("No AI model is connected, so the report lists facts without analysing them.")
    cost = (
        f"At most ${limits.max_cost_usd:g} and {limits.max_tokens:,} tokens of the AI model, "
        f"within {limits.max_seconds:g} seconds."
        if has_model
        else "Free: no AI model is used."
    )
    return {
        "steps": steps,
        "reviewer": "A reviewer then checks every claim.",
        "gaps": gaps,
        "cost": cost,
    }
