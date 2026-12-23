"""Checks the model's words about chances against the forecast tool.

The words are on the screen as they come, so they can't be taken back. What is wrong or missing is
said at the end of the same answer.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from typing import Any

from harness.tools import ToolResult

_SHARE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*(?:%|per ?cent\b)", re.IGNORECASE)
_CHANCE = re.compile(
    r"\b(?:chances?|probabilit(?:y|ies)|probably|likelihood|odds|(?:un)?likely)\b", re.IGNORECASE
)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n")
_NOT_A_FORECAST = {"0", "50", "100"}  # "no better than 50%", "nothing is 100% sure"


def missing_words(text: str, earlier: Sequence[str], results: Sequence[ToolResult]) -> list[str]:
    """Sentences to add to ``text``: a chance no tool gave, and a track record left out.

    ``earlier`` is the question and the chat before it, whose figures the answer may repeat.
    """
    held = list(_numbers([r.model_dump(mode="json") for r in results]))
    allowed = _NOT_A_FORECAST | {f[1] for part in earlier for f in _SHARE.finditer(part)}
    invented = [
        f"{figure}%"
        for sentence in _SENTENCE_END.split(text)
        if _CHANCE.search(sentence)
        for figure in (found[1] for found in _SHARE.finditer(sentence))
        if figure not in allowed and not any(_same(figure, h) for h in held)
    ]
    words = []
    if invented:
        figures = " and ".join(dict.fromkeys(invented))
        words.append(f"Correction: no tool here gave {figures}. Please ignore that figure.")
    said = {float(number.replace(",", "")) for number in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}
    for result in results:
        for forecast in result.data.get("forecasts", []):
            if "track_record" not in forecast or not _gives(text, forecast["probability"]):
                continue
            counts = {forecast["past_forecasts"], forecast["past_right"]}
            short = not forecast["track_record_long_enough"]
            says_short = re.search(r"too short|no track record", text, re.IGNORECASE)
            if (short and not says_short) or (counts != {0} and not counts <= said):
                words.append(forecast["track_record"])
            if forecast["model_retired"] and "retired" not in text.lower():
                words.append(f"Model {forecast['model']} is retired.")
    return list(dict.fromkeys(words))


def _same(figure: str, percent: float) -> bool:
    return round(percent, len(figure.partition(".")[2])) == float(figure)


def _gives(text: str, probability: float) -> bool:
    return any(_same(found[1], probability * 100) for found in _SHARE.finditer(text))


def _numbers(value: Any) -> Iterator[float]:
    """Every share in a tool result, in percent. One may be kept as 0.57 or as 57."""
    if isinstance(value, dict | list):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _numbers(item)
    elif isinstance(value, str):
        yield from (float(found[1]) for found in _SHARE.finditer(value))
    elif isinstance(value, float):
        yield from (abs(value) * 100, abs(value))
