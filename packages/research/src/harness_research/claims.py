"""Checks in code that each claim has a source and that its figures are in that source.

This catches made-up and misread numbers. It can't judge words ("profit doubled"), which is the
reviewer's job.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from harness_research.guard import strip_links
from harness_research.types import Claim, Source

Kind = Literal["money", "percent", "times", "plain"]

_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()  # noqa: SIM905
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})(?:T[\d:.+Z-]*)?")
_WRITTEN_DATE = re.compile(
    rf"\b(?:(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH})|({_MONTH})\s+(\d{{1,2}})(?:st|nd|rd|th)?)\b"
    r"(?:,?\s+(20\d{2}))?",
    re.IGNORECASE,
)
_NUMBER = re.compile(
    r"(?P<money>₹|\$|\b(?:rs\.?|inr|usd)\s?)?"
    r"(?<![A-Za-z0-9])(?P<sign>[+\-\u2212])?(?P<digits>\d[\d,]*(?:\.\d+)?)"
    r"(?P<unit>\s?(?:%|per\s?cent\b|crores?\b|cr\b|lakhs?\b|million\b|billion\b|bn\b|x\b|"
    r"times\b))?",
    re.IGNORECASE,
)
# A glued prefix such as "Rs2500" or "₹2,500" hides the digits from the lookbehind above.
_GLUED = re.compile(r"(₹|\$|\b(?:rs\.?|inr|usd))(?=\d)", re.IGNORECASE)
_FALL = r"fell|falls?|down|dropp?(?:ed|s)|drops?|lost|loses?|declin\w+|slid|slipp?ed|sank|shed"
_RISE = r"rose|rises?|up|gain\w*|climb\w*|advanc\w+|jump\w*|surg\w+|added"
_DIRECTION = re.compile(rf"\b(?:(?P<fall>{_FALL})|(?P<rise>{_RISE}))\b", re.IGNORECASE)
# Counts such as "3 months" or "two of 5" need no source. A price or a percentage always does.
_SMALL = 12


@dataclass(frozen=True, slots=True)
class Figure:
    value: float
    decimals: int
    kind: Kind
    sign: int = 0  # -1 a fall, 1 a rise, 0 unsaid


def figures(text: str) -> list[Figure]:
    """Each number in ``text`` that isn't part of a date, with its unit and direction."""
    text = _WRITTEN_DATE.sub(" ", _ISO_DATE.sub(" ", _GLUED.sub(r"\1 ", text)))
    out = []
    last_end = 0
    for found in _NUMBER.finditer(text):
        plain = found["digits"].replace(",", "")
        unit = (found["unit"] or "").strip().lower()
        kind: Kind = "plain"
        if unit in ("%", "percent", "per cent"):
            kind = "percent"
        elif unit in ("x", "times"):
            kind = "times"
        elif found["money"] or unit:
            kind = "money"
        sign = 0
        if found["sign"]:
            sign = 1 if found["sign"] == "+" else -1
        elif kind == "percent":
            words = list(_DIRECTION.finditer(text, last_end, found.start()))
            if words:
                sign = -1 if words[-1]["fall"] else 1
        last_end = found.end()
        out.append(Figure(float(plain), len(plain.partition(".")[2]), kind, sign))
    return out


def _dates(text: str) -> list[tuple[int | None, int, int]]:
    """Dates written in ``text`` as (year or None, month, day)."""
    out: list[tuple[int | None, int, int]] = [
        (int(y), int(m), int(d)) for y, m, d in _ISO_DATE.findall(text)
    ]
    for day, month, month_first, day_after, year in _WRITTEN_DATE.findall(text):
        name = (month or month_first).lower()[:3]
        out.append((int(year) if year else None, _MONTHS.index(name) + 1, int(day or day_after)))
    return out


def unsupported_figure(claim: str, sources: Sequence[Source]) -> str | None:
    """The first figure or date in ``claim`` that no cited source holds."""
    texts = [f"{s.title}\n{s.text}" for s in sources]
    dated = [
        d for s, text in zip(sources, texts, strict=True) for d in _dates(f"{text}\n{s.as_of}")
    ]
    for year, month, day in _dates(claim):
        if not any(m == month and d == day and year in (None, y) for y, m, d in dated):
            return date(year or 2000, month, min(day, 28)).strftime(f"{day} %B")
    known = [f for text in texts for f in figures(text)]
    for wanted in figures(claim):
        if wanted.kind == "plain" and wanted.decimals == 0 and wanted.value <= _SMALL:
            continue
        if not any(_shows(seen, wanted) for seen in known):
            return f"{'-' if wanted.sign < 0 else ''}{wanted.value:g}"
    return None


def _shows(seen: Figure, wanted: Figure) -> bool:
    """Whether a source's figure is the claim's, rounded the way the claim rounds it."""
    if seen.kind != wanted.kind and wanted.kind != "plain":
        return False
    if seen.sign and wanted.sign and seen.sign != wanted.sign:
        return False
    return abs(round(seen.value, wanted.decimals) - wanted.value) < 1e-9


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
