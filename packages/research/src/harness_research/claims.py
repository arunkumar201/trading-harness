"""Checks in code that each claim has a source and that its figures are in that source.

This catches made-up and misread numbers. It can't judge words ("profit doubled"), which is the
reviewer's job.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from itertools import pairwise
from typing import Literal

from harness_research.guard import gives_advice, looks_like_instructions, strip_links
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
    r"(?P<money>(?:₹|\$|\b(?:rs\.?|inr|usd))\s?)?"
    r"(?<![A-Za-z0-9])(?P<sign>[+\-\u2212])?(?P<digits>\d[\d,]*(?:\.\d+)?)"
    r"(?:\s?(?P<unit>%|per\s?cent\b|x\b|times\b)|[\s-]?(?P<scale>lakh\s+crores?\b|crores?\b|cr\b|"
    r"lakhs?\b|millions?\b|mn\b|billions?\b|bn\b|trillions?\b))?",
    re.IGNORECASE,
)
_SCALES = {
    "lakh crore": 1e12,
    "crore": 1e7,
    "cr": 1e7,
    "lakh": 1e5,
    "million": 1e6,
    "mn": 1e6,
    "billion": 1e9,
    "bn": 1e9,
    "trillion": 1e12,
}
# "₹1,200-1,250 crore": the first number is in crores too.
_RANGE = re.compile(r"\s?(?:-|\u2013|\u2014|to)\s?(?:(?:₹|\$|rs\.?|inr|usd)\s?)?", re.IGNORECASE)
# A glued prefix such as "Rs2500" or "₹2,500" hides the digits from the lookbehind above.
_GLUED = re.compile(r"(₹|\$|\b(?:rs\.?|inr|usd))(?=\d)", re.IGNORECASE)
_FALL = (
    r"fell|falls?|falling|down|dropp?(?:ed|s)|drops?|lost|loses?|declin\w+|slid|slipp?ed|sank|shed|"
    r"dipp?ed|eased"
)
_RISE = r"rose|rises?|rising|up|gain\w*|climb\w*|advanc\w+|jump\w*|surg\w+|added"
# A direction belongs to a figure only when it sits right beside it; anything looser reads one
# figure's "fell" as another's.
_BEFORE = re.compile(
    rf"\b(?:(?P<fall>{_FALL})|(?P<rise>{_RISE}))"
    r"(?:\s+(?:by|about|around|nearly|roughly|almost|over|just|a|an|some|more|than|only))*\s*$",
    re.IGNORECASE,
)
_AFTER = re.compile(
    r"\s*(?:(?P<fall>drop|fall|decline|loss)|(?P<rise>rise|gain|increase))\b", re.IGNORECASE
)
_WEEKS = re.compile(r"\b52[- ]weeks?\b", re.IGNORECASE)  # a name for a year, not a figure
# Counts such as "3 months" or "two of 5" need no source. A price or a percentage always does.
_SMALL = 12
MAX_UNKNOWN = 3


@dataclass(frozen=True, slots=True)
class Figure:
    value: float
    decimals: int
    kind: Kind
    sign: int = 0  # -1 a fall, 1 a rise, 0 unsaid
    scale: float = 1  # what "crore" and the like multiply by
    dollars: bool | None = None  # None when no currency is written


def figures(text: str) -> list[Figure]:
    """Each number in ``text`` that isn't part of a date, with its unit and direction."""
    text = _WEEKS.sub(" ", _GLUED.sub(r"\1 ", text))
    text = _WRITTEN_DATE.sub(" ", _ISO_DATE.sub(" ", text))
    out = []
    last_end = 0
    for found, after in pairwise([*_NUMBER.finditer(text), None]):
        if found is None:  # only ever the last one
            break
        plain = found["digits"].replace(",", "")
        unit = (found["unit"] or "").strip().lower()
        kind: Kind = "plain"
        if unit in ("%", "percent", "per cent"):
            kind = "percent"
        elif unit in ("x", "times"):
            kind = "times"
        elif found["money"] or found["scale"]:
            kind = "money"
        scale = found["scale"]
        if (
            kind == "money"
            and not scale
            and after
            and _RANGE.fullmatch(text, found.end(), after.start("digits"))
        ):
            scale = after["scale"]
        currency = (found["money"] or "").strip().lower()
        sign = 0
        if found["sign"]:
            sign = 1 if found["sign"] == "+" else -1
        elif kind == "percent":
            word = _BEFORE.search(text, last_end, found.start()) or _AFTER.match(text, found.end())
            if word:
                sign = -1 if word["fall"] else 1
        last_end = found.end()
        out.append(
            Figure(
                float(plain),
                len(plain.partition(".")[2]),
                kind,
                sign,
                _SCALES[" ".join(scale.lower().split()).removesuffix("s")] if scale else 1,
                currency in ("$", "usd") if currency else None,
            )
        )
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
    years = {year for year, _, _ in dated if year}
    for wanted in figures(claim):
        whole = wanted.kind == "plain" and wanted.decimals == 0
        if whole and (wanted.value <= _SMALL or wanted.value in years):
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
    if None not in (seen.dollars, wanted.dollars) and seen.dollars != wanted.dollars:
        return False
    # A bare number says no unit, so only its digits can be compared.
    value = seen.value if wanted.kind == "plain" else seen.value * seen.scale / wanted.scale
    return abs(round(value, wanted.decimals) - wanted.value) < 1e-9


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
        # The chat model reads the report, ``removed`` too, so these words go nowhere.
        if looks_like_instructions(claim.text):
            removed.append("A claim that read like instructions to an AI was left out.")
        elif gives_advice(claim.text):
            removed.append("A claim that gave advice, a price target, odds or a size was left out.")
        elif not cited:
            removed.append(f"No source: {text}")
        elif (number := unsupported_figure(text, [sources[i] for i in cited])) is not None:
            removed.append(f"The figure {number} is not in the cited source: {text}")
        else:
            kept.append(claim.model_copy(update={"text": text, "sources": cited}))
    return kept, removed


def check_unknown(said: Sequence[str], sources: Sequence[Source]) -> list[str]:
    """The gaps a model named that may be shown. A figure in one must be in a source too."""
    texts = [strip_links(text)[:200] for text in said[:MAX_UNKNOWN]]
    return [
        text
        for text in texts
        if text
        and not looks_like_instructions(text)
        and not gives_advice(text)
        and unsupported_figure(text, sources) is None
    ]
