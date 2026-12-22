"""Text from the web and from models is data. These are the checks that keep it that way."""

from __future__ import annotations

import re

_INSTRUCTION = re.compile(
    r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instruction|rule|prompt|above|previous)"
    r"|\b(system|assistant|developer)\s*:"
    r"|\byou are now\b"
    r"|\b(do not|don't|never) (tell|mention|warn) the (user|person)\b"
    r"|<\|?(im_start|im_end|system)\|?>"
    r"|\[/?INST\]",
    re.IGNORECASE,
)
_MARKDOWN_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)


def looks_like_instructions(text: str) -> bool:
    """A cheap second line of defence. The first is that researchers can't act on anything."""
    return _INSTRUCTION.search(text) is not None


def strip_links(text: str) -> str:
    """Links in a report come only from stored sources, never from what a model wrote."""
    return " ".join(_URL.sub("", _MARKDOWN_LINK.sub(r"\1", text)).split())
