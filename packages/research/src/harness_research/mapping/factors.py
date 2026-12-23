"""Which factor a headline is about and which way it says the factor moved.

Only words next to each other are read. Anything looser, such as "crude output rises", says
nothing about the direction, so it gets none.
"""

from __future__ import annotations

import re

from harness_research.mapping.exposures import Direction, Factor

_UP = (
    r"(?:rise[sn]?|rose|rising|jump(?:s|ed)?|surg(?:es?|ed|ing)|climb(?:s|ed)?|soar(?:s|ed)?|"
    r"spik(?:es?|ed)|rall(?:y|ies|ied)|gain(?:s|ed)?|increas(?:es?|ed))"
)
_DOWN = (
    r"(?:fall(?:s|ing)?|fell|drop(?:s|ped)?|slip(?:s|ped)?|slid(?:es?)?|eas(?:es?|ed|ing)|"
    r"declin(?:es?|ed)|plung(?:es?|ed)|sink(?:s|ing)?|sank|slump(?:s|ed)?|crash(?:es|ed)?)"
)
# Words that may stand between a subject and its verb without changing what it says.
_FILLER = r"(?:(?:futures|has|have|is|are|may|could|will|set|to|also) ){0,2}"
_MARK = r"(?:hits?|scales?|touch(?:es)?) (?:a )?(?:(?:fresh|new|record|all-time) )+"
# A headline that denies something is not read for direction at all.
_DENIED = re.compile(r"\b(?:no|not|unlikely|fails? to|rules? out)\b", re.IGNORECASE)


def _compile(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(patterns), re.IGNORECASE)


_Patterns = tuple[re.Pattern[str], re.Pattern[str], re.Pattern[str] | None]


def _priced(priced: str, bare: str | None = None) -> _Patterns:
    """(up, down, mentioned) for a price. ``bare`` counts only with a verb right after it."""
    subject = rf"(?:{priced}|{bare})" if bare else rf"(?:{priced})"
    up = _compile(
        rf"\b{subject} {_FILLER}(?:{_UP}\b|{_MARK}highs?\b)",
        rf"\b(?:rising|surging|soaring) (?:{priced})\b",
        rf"\b(?:rise|jump|surge|spike|rally|increase) (?:in|of) (?:{priced})\b",
        rf"\b(?:higher|costlier|dearer) (?:{priced})\b",
    )
    down = _compile(
        rf"\b{subject} {_FILLER}(?:{_DOWN}\b|{_MARK}lows?\b)",
        rf"\b(?:falling|easing|sliding) (?:{priced})\b",
        rf"\b(?:fall|drop|slump|plunge|decline) (?:in|of) (?:{priced})\b",
        rf"\b(?:lower|cheaper) (?:{priced})\b",
    )
    return up, down, _compile(rf"\b(?:{priced})\b")


_NOT_CRUDE = r"(?! (?:palm|bombs?|explosives?|devices?|weapons?|jokes?|remarks?)\b)"
_NOT_OIL = r"(?<!palm )(?<!edible )(?<!cooking )(?<!olive )(?<!hair )"
_RUPEE = r"(?<!Pakistani )(?<!Nepalese )(?<!Lankan )rupee " + _FILLER
_FED = r"\b(?:Fed|Federal Reserve|FOMC) " + _FILLER
_RATES = r"(?: (?:interest|key|policy|benchmark))? rates?\b"
_MONSOON = r"monsoon(?: rains?| rainfall)?(?: \d+(?:\.\d+)?%)?"

# factor: (says it went up, says it went down, mentions it without saying which way)
_FACTORS: dict[Factor, _Patterns] = {
    "crude_oil": _priced(
        rf"crude(?: oil)?(?: prices?)?{_NOT_CRUDE}|brent(?: crude)?(?: prices?)?|"
        rf"{_NOT_OIL}oil prices?",
        rf"{_NOT_OIL}oil",
    ),
    "usd_inr": (  # up means the rupee got weaker
        _compile(
            rf"\b{_RUPEE}(?:weaken(?:s|ed)?|depreciat(?:es?|ed)|{_DOWN})\b",
            rf"\b{_RUPEE}(?:hits?|touches|at) (?:a )?(?:(?:fresh|new|record|all-time) )*low\b",
            r"\b(?:falling|weaker|weakening|sliding) rupee\b|\brupee (?:fall|slide|depreciation)\b",
        ),
        _compile(
            rf"\b{_RUPEE}(?:strengthen(?:s|ed)?|appreciat(?:es?|ed)|recovers?|{_UP})\b",
            r"\b(?:stronger|strengthening|rising) rupee\b|\brupee (?:rally|appreciation)\b",
        ),
        None,
    ),
    "us_rates": (
        _compile(
            _FED + r"(?:raises?|hikes?|lifts?|increases?)" + _RATES,
            r"\bFed(?: signals)? (?:rate )?hike\b|\bFed rate increase\b",
            rf"\bUS(?: interest)? rates {_FILLER}{_UP}\b",
        ),
        _compile(
            _FED + r"(?:cuts?|lowers?|slashes|reduces?)" + _RATES,
            r"\bFed rate cut\b",
            rf"\bUS(?: interest)? rates {_FILLER}{_DOWN}\b",
        ),
        _compile(_FED + r"(?:holds?|keeps?)" + _RATES),
    ),
    "monsoon": (
        _compile(
            r"\babove[- ]normal (?:south ?west )?monsoon\b",
            r"(?<!below )(?<!below-)\bnormal monsoon\b",
            r"\b(?:good|strong|surplus) monsoon\b",
            rf"\b{_MONSOON} above (?:normal|average)\b",
        ),
        _compile(
            r"\bbelow[- ]normal (?:south ?west )?monsoon\b",
            r"\b(?:deficient|weak|poor|failed) monsoon\b",
            r"\bmonsoon deficit\b",
            rf"\b{_MONSOON} below (?:normal|average)\b",
        ),
        _compile(r"\bmonsoon (?:forecast|rains?|rainfall)\b"),
    ),
    "steel": _priced(r"steel prices?"),
    "gold": _priced(r"gold (?:prices?|rates?)|bullion", r"(?<!wins )(?<!won )gold"),
}


def moves(title: str, country: str | None) -> dict[Factor, Direction]:
    """The factors ``title`` is about: 1 up, -1 down, 0 when it doesn't clearly say."""
    found: dict[Factor, Direction] = {}
    for factor, (up, down, mentioned) in _FACTORS.items():
        # The monsoon that matters is India's.
        if factor == "monsoon" and country not in (None, "IN"):
            continue
        went_up, went_down = bool(up.search(title)), bool(down.search(title))
        if went_up or went_down or (mentioned and mentioned.search(title)):
            unsure = title.rstrip().endswith("?") or _DENIED.search(title)
            clear = went_up != went_down and not unsure
            found[factor] = (1 if went_up else -1) if clear else 0
    return found
