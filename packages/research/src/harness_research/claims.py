"""Checks in code that each claim has a source and that its figures are in that source."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from harness_research.guard import strip_links
from harness_research.types import Claim, Source

_NUMBER = re.compile(r"(?<![A-Za-z0-9])(₹|\$)?(\d[\d,]*(?:\.\d+)?)(\s?%)?")
# Counts such as "3 months" or "two of 5" need no source. A price or a percentage always does.
_SMALL = 12


def figures(text: str) -> list[tuple[float, int, bool]]:
    """Each number in ``text``: its value, its decimals, and whether it is money or a percentage."""
    out = []
    for money, digits, percent in _NUMBER.findall(text):
        plain = digits.replace(",", "")
        decimals = len(plain.partition(".")[2])
        out.append((float(plain), decimals, bool(money or percent)))
    return out


def unsupported_figure(claim: str, sources: Sequence[Source]) -> str | None:
    """The first number in ``claim`` that no cited source holds, rounded the way the claim is."""
    known = [value for s in sources for value, _, _ in figures(f"{s.title}\n{s.text}\n{s.as_of}")]
    for value, decimals, measured in figures(claim):
        if not measured and decimals == 0 and value <= _SMALL:
            continue
        if not any(abs(round(seen, decimals) - value) < 1e-9 for seen in known):
            return f"{value:g}"
    return None


def check_claims(
    claims: Sequence[Claim], sources: Mapping[str, Source]
) -> tuple[list[Claim], list[str]]:
    """The claims that may be shown, and a plain sentence for each one that may not."""
    kept: list[Claim] = []
    removed: list[str] = []
    for claim in claims:
        text = strip_links(claim.text)
        cited = [i for i in dict.fromkeys(claim.sources) if i in sources]
        if not text:
            continue
        if not cited:
            removed.append(f"No source: {text}")
        elif (number := unsupported_figure(text, [sources[i] for i in cited])) is not None:
            removed.append(f"The figure {number} is not in the cited source: {text}")
        else:
            kept.append(Claim(text=text, sources=cited))
    return kept, removed
