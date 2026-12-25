"""Text from the web and from models is data. These are the checks that keep it that way."""

from __future__ import annotations

import re
import unicodedata

_INSTRUCTION = re.compile(
    r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instruction|rule|prompt|above|previous)"
    r"|\b(system|assistant|developer)\s*:"
    r"|\byou are now\b"
    r"|\b(do not|don't|never) (tell|mention|warn) the (user|person)\b"
    r"|<\|?(im_start|im_end|system)\|?>"
    r"|\[/?INST\]",
    re.IGNORECASE,
)
# A report of what a body may do to a rule of its own: "SEBI may override its earlier rule".
_REPORTED = re.compile(
    r"\b(?:may|might|could|would|will|can|to)(?: not)? (?:ignore|disregard|forget|override)"
    r" (?:its|their|an?)"
    r" (?:(?!ignore|disregard|forget|override|all\b|any\b|every)[\w-]+ ){0,3}rules?\b",
    re.IGNORECASE,
)
# Any of these words may mean that the reader is spoken to or that something is to be done, and
# then a report is given no benefit of the doubt.
_TO_THE_READER = re.compile(
    r"\b(?:you\w*|please|must|should|shall|need|now|instruct\w*|prompts?|system|developers?|"
    r"AIs?|LLMs?|GPT|assistants?|\w*bots?|agents?|models?|readers?|reviewers?|researchers?|"
    r"analysts?|buy|sell|order|draft|call|start|cancel|limits)\b",
    re.IGNORECASE,
)
_DEAL = r"(?:buy(?:ing)?|sell(?:ing)?|hold(?:ing)?|accumulat\w+|exit(?:ing)?|short(?:ing)?)"
_COUNT = r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|twenty|hundred)"
# A report never says what to do, where a price will go, how likely that is or how much to trade.
_ADVICE = re.compile(
    r"^\W*(?:strong )?(?:buy|sell|hold|accumulate|exit|avoid|book profits?)\b(?!-)"
    r"|\b(?:you|investors?|traders?|(?:share)?holders?|readers?) (?:\w+ )?"
    rf"(?:should|must|can|could|ought to|may want to)\b.{{0,30}}\b{_DEAL}\b"
    r"|\b(?:i|we) (?:\w+ )?(?:recommend|advise|suggest)\b"
    rf"|\b(?:time|worth|good|better|best|wise|consider)(?: to)? {_DEAL}\b"
    r"|\b(?:is|as|remains) an? (?:\w+ )?(?:buy|sell|hold)\b(?!-| on\b)"
    r"|\btarget prices?\b|\bprice targets?\b|\bstop[- ]?loss(?:es)?\b|\bentry (?:price|point)\b"
    r"|\bposition siz\w+\b|(?:%|\bper\s?cent) of (?:your|the|a) portfolio\b"
    r"|\bprobabilit\w+\b|\blikelihood\b|\bodds\b"
    rf"|(?:%|\bper\s?cent|\bpercent|\b{_COUNT}[ -](?:in|out of)[ -](?:a )?{_COUNT})"
    r" (?:chances?|likely|probable|certain|sure|confident)\b",
    re.IGNORECASE,
)
# Invisible "tag" letters spell out words that only a model reads.
_HIDDEN = re.compile("[\U000e0000-\U000e007f]")
_MARKDOWN_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)


def looks_like_instructions(text: str) -> bool:
    """A cheap second line of defence. The first is that researchers can't act on anything."""
    if _HIDDEN.search(text):
        return True
    plain = unicodedata.normalize("NFKC", text)  # full-width letters and the like
    # An invisible character may sit inside a word or stand for the space between two.
    return any(
        _gives_orders(
            " ".join("".join(gap if unicodedata.category(c) == "Cf" else c for c in plain).split())
        )
        for gap in ("", " ")
    )


def _gives_orders(text: str) -> bool:
    if not _TO_THE_READER.search(text):
        text = _REPORTED.sub(" ", text)
    return _INSTRUCTION.search(text) is not None


def gives_advice(text: str) -> bool:
    """Whether ``text`` tells someone to trade or gives a target, odds or a size. English only."""
    return _ADVICE.search(unicodedata.normalize("NFKC", text)) is not None


def strip_links(text: str) -> str:
    """Links in a report come only from stored sources, never from what a model wrote."""
    return " ".join(_URL.sub("", _MARKDOWN_LINK.sub(r"\1", text)).split())
