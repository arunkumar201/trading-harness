"""Checks the model's amounts of sales, profit, debt and cash against the tools' answers.

As with chances, the words are on the screen already, so a wrong one is named at the end.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from decimal import Decimal, InvalidOperation
from typing import Any

from harness.tools import ToolResult

_UNITS = {
    "thousand": 10**3,
    "lakh": 10**5,
    "million": 10**6,
    "mn": 10**6,
    "crore": 10**7,
    "cr": 10**7,
    "billion": 10**9,
    "bn": 10**9,
    "lakh crore": 10**12,
}
_AMOUNT = re.compile(
    r"(\d[\d,]*(?:\.\d+)?)\s*(lakh crore|thousand|lakh|million|mn|crore|cr|billion|bn)s?\b",
    re.IGNORECASE,
)
_ABOUT = re.compile(
    r"\b(?:sales|revenues?|turnover|profits?|loss(?:es)?|earnings|debts?|borrowings?|cash)\b",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n")


def invented_amounts(text: str, earlier: Sequence[str], results: Sequence[ToolResult]) -> list[str]:
    """A sentence to add to ``text`` when it gives an amount that no tool gave.

    ``earlier`` is the question and the chat before it, whose figures the answer may repeat.
    """
    held = {value for part in earlier for value, _, _ in _amounts(part)}
    for result in results:
        unit = _UNITS.get(str(result.data.get("unit")), 1)
        held.update(_held(result.model_dump(mode="json"), unit))
    wrong = [
        said
        for sentence in _SENTENCE_END.split(text)
        if _ABOUT.search(sentence)
        for value, last_place, said in _amounts(sentence)
        # Rounded as it was said: 1,235 crore stands for 1,234.56 crore.
        if not any(abs(value - known) * 2 <= last_place for known in held)
    ]
    if not wrong:
        return []
    figures = " and ".join(dict.fromkeys(wrong))
    return [f"Correction: no tool here gave {figures}. Please ignore that figure."]


def _amounts(text: str) -> Iterator[tuple[Decimal, Decimal, str]]:
    """The value of each amount, what its last digit stands for, and the words."""
    for found in _AMOUNT.finditer(text):
        digits = found[1].replace(",", "")
        unit = _UNITS[found[2].lower()]
        last_place = Decimal(unit).scaleb(-len(digits.partition(".")[2]))
        yield Decimal(digits) * unit, last_place, found[0]


def _held(value: Any, unit: int) -> Iterator[Decimal]:
    if isinstance(value, dict | list):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _held(item, unit)
    elif isinstance(value, str):
        yield from (amount for amount, _, _ in _amounts(value))
        try:
            number = Decimal(value)
        except InvalidOperation:
            return
        if number.is_finite():
            yield abs(number) * unit
    elif isinstance(value, int | float) and not isinstance(value, bool):
        yield abs(Decimal(str(value))) * unit
