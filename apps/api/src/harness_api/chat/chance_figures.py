"""Finds the figures in a sentence that state a chance, however they are written.

"82%", "0.82", "4 in 5", "4/5", "odds of 4 to 1" and "eighty percent" are all read. A price
change or a charge is told apart by the words right beside the figure, never by its size.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum


class Kind(Enum):
    CHANCE = "chance"  # only a chance in a tool result backs it
    FIGURE = "figure"  # beside talk of a chance, but maybe not one: any tool figure backs it


@dataclass(frozen=True, slots=True)
class Figure:
    percent: float
    decimals: int  # how many were written, counted in percent
    kind: Kind
    before: str  # the words of its sentence before it, and after it
    after: str
    parts: tuple[float, float] | None = None  # the 71 and the 132 of "71 out of 132"

    def same(self, percent: float) -> bool:
        return abs(percent - self.percent) <= 0.5 * 0.1**self.decimals + 1e-9


# --- the words around a figure ----------------------------------------------------------------

_SURE_NOUN = (
    r"chances?|probabilit(?:y|ies)|probable|likelihoods?|odds|(?:win|success|hit|strike)[\s-]rates?"
)
# A risk is as often advice ("keep it under 5%"), so talk of one alone ties no figure to a chance.
_NOUN = rf"(?:{_SURE_NOUN}|risk(?= (?:of|that) [a-z]))"
_LIKELY = r"(?:un)?likely|probably"
_SURE = (
    r"(?:un)?sure|(?:un)?certain(?:ty)?|convinced|conviction|positive|bet|shot|bullish|bearish"
    r"|confident|confidence(?! (?:interval|level|band))"
)
TALKS_OF_CHANCE = re.compile(rf"\b(?:{_NOUN}|{_LIKELY})\b", re.IGNORECASE)
_COMING = re.compile(
    rf"\b(?:{_NOUN}|{_LIKELY}|{_SURE}|will|going to|should|expect\w*|forecasts?|predict\w*"
    r"|bullish|bearish|rise|fall|next (?:day|week|month|session))\b",
    re.IGNORECASE,
)
_FEW = r"(?: (?:by|to|about|around|nearly|just|only|some|over|under|almost|roughly|a|an|another|of|above|below|as much as|(?:more|less) than))*"  # noqa: E501
_SIGN = r"\s*[(+\-\u2212~≈]*\s*$"
_MOVED = (
    r"fell|fallen|falling|rose|risen|gained|lost|dropped|slipped|climbed|jumped|added|shed|declined"
    r"|advanced|moved|changed|returned|surged|slid|sank|grew|shrank"
)
_NOT_A_CHANCE = (
    r"charges?|charged|brokerage|fees?|tax(?:es)?|stt|gst|stamp duty|commission|costs?|slippage"
    r"|interest|yields?|dividends?|weights?|margin|volatility|drawdown|scores?|rsi|beta|ratio|sharpe"
    r"|correlation|t-stat|stop[- ]?loss|limits?|inflation|repo rate"
    r"|confidence (?:interval|level|band)"
)
_MOVES = (
    r"rises?|rising|falls?|falling|gains?|gaining|drops?|climbs?|returns?|jumps?|loss(?:es)?|los(?:es?|ing)"
    r"|moves?"
    r"|upside|downside|targets?|range|corrections?"
)
_OFTEN = r"(?:of (?:the time|(?:[\w-]+ ){0,2}(?:cases|setups|instances|occasions))|cases)\b"
_COUNTED = r"sessions?|days?|weeks?|months?|years?|stocks?|shares?|trades?|forecasts?|finished|past"
_ORDINARY_BEFORE = re.compile(
    rf"\b(?:{_MOVED}){_FEW}{_SIGN}"
    rf"|(?:\b(?:is|was|are|were|now|closed|ended|finished|trading|traded)|'s|[,(;:|]|^)"
    rf"\s*(?:up|down){_FEW}{_SIGN}"
    rf"|\b(?:sentiment|pay|{_NOT_A_CHANCE})"
    rf"(?: (?:is|are|was|were|at|comes?|for|on|the|adds?|delivery|intraday))*"
    rf":?{_FEW}{_SIGN}"
    rf"|\bpay{_FEW} ₹\s?[\d,.]*\d\s*\($"
    rf"|\b(?:{_MOVES}|move) (?:of|(?:by )?(?:more|less) than){_SIGN}",  # its size
    re.IGNORECASE,
)
_ORDINARY_AFTER = re.compile(
    rf"\s*(?:up|down|higher|lower|above|below|off|(?:\w+ )?(?:{_NOT_A_CHANCE}))\b"
    rf"|\s*(?!{_OFTEN})of (?!(?:an? )?(?:{_MOVES})\b)",
    re.IGNORECASE,
)
_MAYBE_BEFORE = re.compile(rf"\b(?:{_MOVES}){_FEW}{_SIGN}", re.IGNORECASE)
_MAYBE_AFTER = re.compile(rf"\s*(?:\w+ )?(?:{_MOVES})\b", re.IGNORECASE)
_COUNTED_AFTER = re.compile(rf"\s*(?:\w+ )?(?:{_COUNTED})\b", re.IGNORECASE)
_THEN_CHANCE = re.compile(
    rf"(?:[\s-]+(?!and\b|but\b|so\b|or\b|which\b|will\b|is\b|are\b)\w+){{0,2}}"
    rf"[\s-]+(?:{_NOUN}|{_LIKELY})\b|\s*{_OFTEN}",
    re.IGNORECASE,
)

# "the chance of a gain is 82%": the gain says what the chance is of, not what the figure is.
_OF_WHAT = re.compile(
    rf"\b({_NOUN})(?: (?:of|for|on) (?:an? )?(?:{_MOVES})\b)(?<!ing)(?!(?: of)? \d)", re.IGNORECASE
)
# "The chance of a dividend is": the words after "of" say of what, so a charge or a limit named
# among them doesn't make the figure one.
_SAID_OF = re.compile(
    rf"\b(?:{_NOUN}) (?:of|for|that) "
    rf"(?:(?!\b(?:is|are|was|were|but|while|when|if|where)\b)[^,;!?%\n\u2014]){{0,80}}"
    rf"(?:\b(?:is|are|was|were)|:){_FEW}{_SIGN}",
    re.IGNORECASE,
)
# "For the other one it is 82%", right after a sentence that gave a chance.
_POINTS_AT = re.compile(rf"(?:\b(?:is|at|has|gets)|[,:]){_FEW}{_SIGN}", re.IGNORECASE)
_OF_A_MOVE = re.compile(rf"\b(?:{_MOVES}|returns?)\b", re.IGNORECASE)
# ", I think," and ", before costs," part no chance from its figure.
_ASIDE = re.compile(
    r",\s*(?:i think|i guess|i believe|i'd say|in my view|(?:before|after|net of)\b[^,.]{0,30}),",
    re.IGNORECASE,
)
_NO_BREAK = r"(?:(?!\b(?:but|and|while)\b)[^,;!?\n\u2014])"
_CHANCE_BEFORE = re.compile(
    rf"\b(?:{_NOUN})\b{_NO_BREAK}{{0,80}}$|\b(?:{_SURE})\b{_NO_BREAK}{{0,15}}$", re.IGNORECASE
)
_CHANCE_AFTER = re.compile(
    rf"{_NO_BREAK}{{0,25}}\b{_NOUN}\b|[\s-]*(?:\w+ )?(?:un)?likely\b"
    r"|\s*,?\s*probably\s*(?:[.;!)]|$)"
    rf"|[\s-]*(?:\w+ )?(?:{_SURE})\b"
    rf"|\s*{_OFTEN}|\s*(?:that )?(?:it|the (?:stock|share|price)) (?:will|rises|falls|goes)\b"
    rf"|\s*for an? (?:{_MOVES})\b",
    re.IGNORECASE,
)
# "It will rise (82%)", "A gain is likely, I'd say 82%."
_EXPECTS = re.compile(
    rf"\b(?:will|may|might|could|going to|should|expect\w*|predict\w*|{_LIKELY}|bullish|bearish)\b"
    r".*[,(:\u2013\u2014-]\s*(?:(?:about|around|roughly|say|i'd say|i think|i'd put it at) )*$",
    re.IGNORECASE | re.DOTALL,
)
# "Expected return: 1.2%", and "You will pay ₹18 (0.12%)", where the figure explains the rupees.
_EXPECTED_MOVE = re.compile(
    rf"\bexpected (?:\w+ )?(?:{_MOVES})\b[^,;:!?]*:\s*$|₹\s?[\d,.]*\d\s*\($", re.IGNORECASE
)
_SIGNED = re.compile(r"(?:^|[\s(:|])[+\-\u2212]$")  # a chance has no sign
_COSTS = re.compile(rf"\b(?:{_NOT_A_CHANCE})\b", re.IGNORECASE)
_ALONE = re.compile(r"\s*(?:[).,;!]|$)")
# What is left of "I'd put it at about 82%, I think."
_FILLER = re.compile(
    r"\b(?:i|i'd|i'll|i'm|d|ll|m|s|say|said|think|guess|put|would|call|it|it's|its|is|at|that|that's"
    r"|this|the|a|an|my|so|yes|no|well|about|around|approximately|approx|roughly|nearly|almost"
    r"|maybe|perhaps|close|to|near|answer|figure|estimate|number|honestly|probably|likely|over"
    r"|under|more|less|than|for|in|next|\d+ sessions?|sessions?|week|month)\b"
    rf"|\b(?:up|down|{_MOVES})\s*:|[\W_]",
    re.IGNORECASE,
)

# A figure alone beside one of these is as likely the change over that time as a chance.
_PERIOD_OR_MOVE = re.compile(
    rf"\b(?<!next )(?:week|month)\b|\b(?:up|down|{_MOVES})\s*:", re.IGNORECASE
)

# --- how a figure is written ------------------------------------------------------------------

_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()  # noqa: E501, SIM905
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()  # noqa: SIM905
_VALUES = {word: n for n, word in enumerate(_ONES)} | {w: 20 + 10 * n for n, w in enumerate(_TENS)}
_ONE = "|".join(_ONES)
_WORD = rf"(?:(?:{'|'.join(_TENS)})(?:[\s-](?:{'|'.join(_ONES[1:10])}))?|{_ONE})"
_POINT = re.compile(
    rf"\b({_WORD}) point ((?:{'|'.join(_ONES[:10])})(?: (?:{'|'.join(_ONES[:10])}))*)\b",
    re.IGNORECASE,
)
_NUMBER_WORD = re.compile(rf"\b{_WORD}\b", re.IGNORECASE)
_HUNDRED = re.compile(r"\b(?:a|one) hundred\b", re.IGNORECASE)
_PART = re.compile(
    r"\b(one|two|three|four|five|six|seven|eight|nine)[\s-](third|quarter|fifth|tenth)s?\b",
    re.IGNORECASE,
)
_PARTS = {"third": 3, "quarter": 4, "fifth": 5, "tenth": 10}

_PERCENT_SIGN = r"(?:-odd)?[\s-]*(?:%|per[\s-]?cent\b|pct\b)"
_FIGURE = re.compile(
    r"(?<![\w.,₹$/])(?:"
    rf"(?P<low>\d{{1,3}}(?:\.\d+)?)(?={_PERCENT_SIGN}|\s*(?:-|\u2013|to|and|or)\s*\d{{1,3}}"
    rf"(?:\.\d+)?{_PERCENT_SIGN})(?:{_PERCENT_SIGN})?"
    r"|(?P<x>\d{1,3})(?:\s*times)?(?:[\s-]+(?:in|out of)[\s-]+(?:every )?|\s*(?P<slash>/)\s*)"
    r"(?P<y>\d{1,3})(?![\d/]|\.\d)(?:\s*times)?"
    r"|(?P<for>\d{1,3})\s*(?:-|:|to)\s*(?P<against>\d{1,3})(?![\d/%]|\.\d)"
    r"|(?P<decimal>0?\.\d+)(?![\d/])"
    r"|(?P<whole>[1-9]\d?(?:\.\d+)?)(?=\s*(?:[.,;!)|]\D|[.,;!)|]?$))"
    r")",
    re.IGNORECASE,
)
_ODDS_BEFORE = re.compile(rf"\bodds\b{_NO_BREAK}{{0,40}}$", re.IGNORECASE)
_ODDS_AFTER = re.compile(r"\s*(?:odds|on\b|against)", re.IGNORECASE)
_IS = re.compile(
    r"(?:\b(?:is|are|at|of|about|around|roughly|put|probability|likelihood|chance)|[:=(|])\s*$",
    re.IGNORECASE,
)
_P_IS = re.compile(r"\bp\s*(?:\([^)]*\))?\s*[=:≈]\s*$", re.IGNORECASE)
_SCORE_AFTER = re.compile(r"\s*(?:\w+ )?(?:score|rating)", re.IGNORECASE)


def plain(text: str) -> str:
    """The text with its number words as digits, and no Markdown marks or invisible characters."""
    text = "".join(
        c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf"
    )
    text = re.sub(r"[*_`]+", "", text).replace("\u2019", "'")
    text = _HUNDRED.sub("100", text)
    text = _PART.sub(_fraction, text)
    text = _POINT.sub(
        lambda f: f"{_value(f[1])}." + "".join(str(_value(w)) for w in f[2].split()), text
    )
    return _NUMBER_WORD.sub(lambda found: str(_value(found[0])), text)


def asks_for_a_chance(question: str) -> bool:
    """Whether a figure alone would answer ``question`` with a chance, not with a cost."""
    return _COMING.search(question) is not None and _COSTS.search(question) is None


def _shortened(sentence: str) -> str:
    return _ASIDE.sub(" ", _OF_WHAT.sub(r"\1 of that", plain(sentence)))


def _value(word: str) -> int:
    return sum(_VALUES[part] for part in re.split(r"[\s-]", word.lower()))


def _fraction(found: re.Match[str]) -> str:
    top, bottom = _VALUES[found[1].lower()], _PARTS[found[2].lower()]
    # "One quarter" and "two quarters" are mostly three and six months.
    return f"{top}/{bottom}" if top < bottom and (bottom != 4 or top == 3) else found[0]


def figures(
    sentence: str, lead: str = "", *, about_chance: bool = False, follows: bool = False
) -> Iterator[Figure]:
    """The figures of one sentence that state a chance, or stand in talk of one.

    ``lead`` is a sentence before it that spoke of a chance and gave no figure. ``about_chance``
    says that chances are the subject, so a figure that stands alone, as in "I'd say 82%.", is one.
    ``follows`` says that the sentence before gave a chance, as in "For the other one it is 82%.".
    """
    head = f"{_shortened(lead).strip()} " if lead else ""
    text = head + _shortened(sentence)
    named = re.search(rf"\b(?:{_SURE_NOUN})\b", text, re.IGNORECASE) is not None
    talks = TALKS_OF_CHANCE.search(text) is not None
    for found in _FIGURE.finditer(text, len(head)):
        # Only the words near a figure, so that a long sentence with many takes no longer for each.
        before = text[max(found.start() - 200, 0) : found.start()]
        after = text[found.end() : found.end() + 100]
        read = _read(found, before, after)
        if read is None:
            continue
        percent, decimals, parts, bare_number = read
        rest, alone = "", False  # in a long sentence no figure stands alone
        if about_chance and len(text) - len(head) < 200:
            rest = text[len(head) : found.start()] + text[found.end() :]
            alone = not _FILLER.sub("", _FIGURE.sub("", rest))
        often = "times" in found[0].lower() and _COUNTED_AFTER.match(after) is None
        may_be_a_move = _PERIOD_OR_MOVE.search(rest) is not None and not bare_number
        unsure = alone and not often and may_be_a_move
        kind = _kind(
            before,
            after,
            alone=(alone and not unsure) or often,
            named=named,
            talks=talks,
            follows=follows and not found["whole"],  # "The P/E is 25." is no chance
        )
        if unsure and kind is None:
            kind = Kind.FIGURE
        if bare_number and kind is not Kind.CHANCE:
            continue  # a plain number is a chance only when the words tie it to one
        if kind is not None:
            yield Figure(percent, decimals, kind, before, after, parts)


def _read(
    found: re.Match[str], before: str, after: str
) -> tuple[float, int, tuple[float, float] | None, bool] | None:
    """In percent, its decimals, both numbers of a ratio, and whether it is a bare number."""
    if low := found["low"]:
        return float(low), _decimals(low), None, False
    if found["x"]:
        x, y = float(found["x"]), float(found["y"])
        if not 0 <= x <= y or y == 0 or _SCORE_AFTER.match(after):
            return None
        return 100 * x / y, 0, (x, y), found["slash"] is not None
    if found["for"]:
        if not (_ODDS_BEFORE.search(before) or _ODDS_AFTER.match(after)):
            return None
        x, y = float(found["for"]), float(found["against"])
        return (100 * x / (x + y), 0, (x, y), True) if x + y else None
    if decimal := found["decimal"]:
        return 100 * float(decimal), max(_decimals(decimal) - 2, 0), None, not _P_IS.search(before)
    whole = found["whole"]
    return (float(whole), _decimals(whole), None, True) if _IS.search(before) else None


def _decimals(number: str) -> int:
    return len(number.partition(".")[2])


def _kind(
    before: str, after: str, *, alone: bool, named: bool, talks: bool, follows: bool
) -> Kind | None:
    if _SIGNED.search(before) and not named:
        return None
    if alone or _P_IS.search(before):
        return Kind.CHANCE
    chance_next = _THEN_CHANCE.match(after) is not None
    if not chance_next:
        if _SAID_OF.search(before):
            return Kind.CHANCE
        if _ORDINARY_BEFORE.search(before) or _ORDINARY_AFTER.match(after):
            return None
        if _EXPECTED_MOVE.search(before):
            return Kind.FIGURE
        if _ALONE.match(after) and not _COSTS.search(before):
            pointed = follows and _POINTS_AT.search(before) and not _OF_A_MOVE.search(before)
            if pointed or _EXPECTS.search(before):
                return Kind.CHANCE
        if _MAYBE_BEFORE.search(before) or _MAYBE_AFTER.match(after):
            return Kind.FIGURE if talks else None
        if _COUNTED_AFTER.match(after):
            return Kind.FIGURE if named else None
    if _CHANCE_BEFORE.search(before) or _CHANCE_AFTER.match(after):
        return Kind.CHANCE
    return Kind.FIGURE if named else None
