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
        _INSTRUCTION.search(
            " ".join("".join(gap if unicodedata.category(c) == "Cf" else c for c in plain).split())
        )
        for gap in ("", " ")
    )


def strip_links(text: str) -> str:
    """Links in a report come only from stored sources, never from what a model wrote."""
    return " ".join(_URL.sub("", _MARKDOWN_LINK.sub(r"\1", text)).split())
