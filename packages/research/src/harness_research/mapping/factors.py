"""Which factor a headline is about and which way it says the factor moved.

For an event such as a war or a tariff, up means that it grows or is imposed.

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

_NEVER = re.compile(r"(?!)")
_FEW = r"(?:[\w%.,-]+ ){0,4}?"
_IMPOSES = (
    r"impos(?:es?|ed)|slaps?|slapped|tighten(?:s|ed)?|expand(?:s|ed)?|widen(?:s|ed)?|"
    r"rais(?:es?|ed)|hik(?:es?|ed)|doubl(?:es?|ed)|lev(?:y|ies|ied)|extend(?:s|ed)?"
)
_REMOVES = (
    r"lift(?:s|ed)?|eas(?:es?|ed)|remov(?:es?|ed)|waiv(?:es?|ed)|relax(?:es|ed)?|"
    r"suspend(?:s|ed)?|scrap(?:s|ped)?|withdraw(?:s|n)?|withdrew|cuts?|lower(?:s|ed)?|"
    r"reduc(?:es?|ed)|halv(?:es?|ed)"
)
_ON_INDIA = rf"tariffs? {_FEW}on {_FEW}Indian?\b"
_DUTY = r"(?:safeguard|anti-dumping|import) dut(?:y|ies)\b"
_WAR = r"(?:war|conflict|fighting|hostilities)"
_PEACE = r"(?:ceasefire|truce|peace (?:deal|agreement))"
_AGREED = r"deals?|pacts?|agreements?|accords?|truces?|balance|chord|note|tone"  # "strikes a deal"
_FIGHTING: _Patterns = (
    _compile(
        rf"\b{_WAR} (?:in [\w ]+? )?(?:has |have )?(?:br(?:eaks?|oke) out|erupt(?:s|ed)?|"
        r"escalat(?:es?|ed)|intensif(?:y|ies|ied)|widen(?:s|ed)?|spreads?|flares? up)\b",
        r"\b(?:air|missile|drone|rocket)[- ]?(?:strikes?|attacks?)\b",
        r"\b(?:fir(?:es?|ed)|launch(?:es|ed)?) (?:\w+ )?(?:missiles|rockets|drones)\b",
        r"\blaunch(?:es|ed)? (?:\w+ ){0,2}(?:strikes|attacks) (?:on|against)\b",
        rf"\b(?:strikes?|struck|bombs?|bombed) (?!(?:\w+ ){{0,3}}(?:{_AGREED})\b|in\b)"
        r"(?:\w+ ){0,4}(?:Iran|Israel|Iraq|Yemen|Pakistan|India)\b",
        r"\b(?:declares? war|invad(?:es?|ed))\b",
        rf"\b{_PEACE} (?:collaps(?:es?|ed)|breaks? down|violated|ends?|ended)\b",
    ),
    _compile(
        rf"\b(?:agrees?|agreed|announc(?:es?|ed)|sign(?:s|ed)?|reach(?:es|ed)?) "
        rf"(?:to |on )?(?:an? )?{_PEACE}\b",
        rf"\b{_PEACE} (?:agreed|signed|announced|reached|takes effect|begins|holds)\b",
        rf"\b{_WAR} (?:ends?|ended|eas(?:es?|ed))\b",
    ),
    _compile(rf"\b(?:{_WAR}|{_PEACE}|peace talks)\b"),
)
# Wars that are figures of speech, history, sport or practice.
_NO_FIGHT = (
    r"\b(?:trade|price|tariff|currency|bidding|culture|turf|star|cold|world) wars?\b|"
    r"\bwar (?:of words|rooms?|memorials?|museums?|films?|movies?|veterans?|heroes|games?)\b|"
    r"\b(?:drills?|exercises?|mock|simulat\w+|anniversary|films?|movies?|cricket|hockey|"
    r"(?:world|asia) cup|trophy|match)\b"
)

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
    "west_asia_conflict": _FIGHTING,
    "pakistan_conflict": _FIGHTING,
    "russia_oil_sanctions": (
        _compile(
            rf"\b(?:{_IMPOSES}) {_FEW}sanctions\b",
            r"\b(?:new|fresh|tougher) (?:\w+ )?sanctions\b",
            r"\b(?:(?-i:US|EU|UK)|Trump) sanctions (?:Russian|Rosneft|Lukoil)\b",
        ),
        _compile(
            rf"\b(?:{_REMOVES}) {_FEW}sanctions\b",
            r"\bsanctions (?:waiver|relief|lifted|eased|removed|waived)\b",
        ),
        _compile(r"\bsanction(?:s|ed)\b"),
    ),
    "us_tariffs_on_india": (
        _compile(
            rf"\b(?:{_IMPOSES}) {_FEW}{_ON_INDIA}",
            rf"\b{_ON_INDIA} (?:\w+ )?(?:raised|doubled|hiked|imposed)\b",
        ),
        _compile(
            rf"\b(?:{_REMOVES}) {_FEW}{_ON_INDIA}",
            rf"\b{_ON_INDIA} (?:\w+ )?(?:cut|lowered|reduced|halved|removed)\b",
        ),
        _compile(rf"\b{_ON_INDIA}", r"(?-i:\bUS) tariffs?\b"),
    ),
    "steel_import_duty": (
        _compile(rf"\b(?:{_IMPOSES}) {_FEW}{_DUTY}"),
        _compile(rf"\b(?:{_REMOVES}) {_FEW}{_DUTY}"),
        _compile(rf"\b{_DUTY}"),
    ),
    # Nothing in an election headline says which way shares go, so it is only ever mentioned.
    "india_election": (
        _NEVER,
        _NEVER,
        _compile(
            r"\bLok Sabha (?:elections?|polls?|results?)\b",
            r"\bIndia(?:n|['’]s)? general elections?\b",  # noqa: RUF001 (news uses the curly mark)
        ),
    ),
}

# Events need more than one word to be sure: (each of these is in the title, none of these is).
_CONDITIONS: dict[Factor, tuple[tuple[re.Pattern[str], ...], re.Pattern[str]]] = {
    "west_asia_conflict": (
        (
            _compile(
                r"\b(?:Iran(?:ian)?|Israeli?|Iraqi?|Yemen|Houthis?|Hormuz|Red Sea|Saudi Arabia|"
                r"Persian Gulf|Middle East|West Asia)\b"
            ),
        ),
        _compile(_NO_FIGHT, r"\bPakistani?\b"),
    ),
    "pakistan_conflict": (
        (_compile(r"\bPakistani?\b"), _compile(r"\bIndian?\b|\bOperation Sindoor\b")),
        _compile(_NO_FIGHT),
    ),
    "russia_oil_sanctions": (
        (_compile(r"\b(?:Rosneft|Lukoil|Russian (?:oil|crude|tankers?|energy)|shadow fleet)\b"),),
        _NEVER,
    ),
    "us_tariffs_on_india": (
        (_compile(r"(?-i:\bU\.?S\b)|\bTrump\b|\bWashington\b"), _compile(r"\bIndian?\b")),
        # Tariffs on one kind of goods say nothing about the exporters in the table.
        _compile(r"\b(?:pharma\w*|drugs?|medicines?|steel|alumini?um|chips?|films?)\b"),
    ),
    "steel_import_duty": (
        (_compile(r"\bsteel\b"), _compile(r"\b(?:India|government|govt|centre|DGTR)\b")),
        _compile(r"(?-i:\b(?:US|EU|UK)\b)|\b(?:Trump|Europe\w*|Canada|Mexico|Vietnam|Turkey)\b"),
    ),
}


def _applies(factor: Factor, title: str) -> bool:
    needed, barred = _CONDITIONS.get(factor, ((), _NEVER))
    return all(p.search(title) for p in needed) and not barred.search(title)


def moves(title: str, country: str | None) -> dict[Factor, Direction]:
    """The factors ``title`` is about: 1 up, -1 down, 0 when it doesn't clearly say."""
    found: dict[Factor, Direction] = {}
    for factor, (up, down, mentioned) in _FACTORS.items():
        # The monsoon that matters is India's.
        if factor == "monsoon" and country not in (None, "IN"):
            continue
        if not _applies(factor, title):
            continue
        went_up, went_down = bool(up.search(title)), bool(down.search(title))
        if went_up or went_down or (mentioned and mentioned.search(title)):
            unsure = title.rstrip().endswith("?") or _DENIED.search(title)
            clear = went_up != went_down and not unsure
            found[factor] = (1 if went_up else -1) if clear else 0
    return found
