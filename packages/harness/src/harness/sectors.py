"""The words people use for a sector, so that "bank stocks" finds the stocks marked ``Banks``."""

from __future__ import annotations

import re

# The first word is the sector. A price source may write it in any of these ways too.
_WORDS: tuple[tuple[str, ...], ...] = (
    ("banks", "bank", "banking"),
    ("it", "tech", "technology", "software", "information technology"),
    ("energy", "power", "oil", "oil and gas", "oil & gas", "renewables"),
    ("pharma", "pharmaceutical", "pharmaceuticals", "healthcare", "drug"),
    ("auto", "autos", "automobile", "automobiles", "automotive", "car"),
    ("fmcg", "consumer goods", "consumer"),
    ("metals", "metal", "steel", "mining"),
    ("infra", "infrastructure", "construction", "cement"),
)
_SECTOR_OF = {word: words[0] for words in _WORDS for word in words}
_ANY = "|".join(sorted(map(re.escape, _SECTOR_OF), key=len, reverse=True))
_STOCKS = r"(?:stocks?|shares?|companies|sector|names)"
_ASKED = re.compile(
    rf"\b({_ANY}) (?:sector )?{_STOCKS}\b|\b{_STOCKS} (?:in|from|of) (?:the )?({_ANY})\b"
)
_ALONE = re.compile(rf"(?:(?:show|list) )?(?:me )?(?:all )?(?:the )?({_ANY})[.?!]*")


def sector_key(name: str) -> str:
    """One name for each sector: ``Banks``, ``bank`` and ``Banking`` are all ``banks``."""
    plain = " ".join(name.lower().split())
    return _SECTOR_OF.get(plain, plain)


def asked_sector(text: str) -> str | None:
    """The sector whose stocks a question is about, or None. Only "it stocks" means IT."""
    plain = " ".join(text.lower().split())
    if found := _ASKED.search(plain):
        return _SECTOR_OF[found[1] or found[2]]
    if (alone := _ALONE.fullmatch(plain)) and alone[1] != "it":
        return _SECTOR_OF[alone[1]]
    return None


__all__ = ["asked_sector", "sector_key"]
