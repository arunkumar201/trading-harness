"""Checks the model's words about chances against the tool results.

``ChanceGate`` holds the words back until a sentence is whole, and a sentence with a chance that no
tool gave is never sent. ``missing_words`` reads the finished answer once more, for a track record
that was left out.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from typing import Any

from harness.tools import ToolResult

from harness_api.chat.chance_figures import (
    TALKS_OF_CHANCE,
    Figure,
    Kind,
    asks_for_a_chance,
    figures,
    plain,
)

WITHHELD = "(I left out a sentence here, because it gave a chance that no tool result holds.)"
LEFT_OUT = "left out, as no tool gave it"

_SHARE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*(?:%|per ?cent\b)", re.IGNORECASE)
_SENTENCE_END = re.compile(r"[.!?\u0964][\"'\u201d\u2019)\]*_]*\s+(?=[^\sa-z])|\n")
_GOES_ON = re.compile(
    r"^\s*\d+[.)]?\s*$|\b(?:approx|vs|e\.g|i\.e|etc|no|rs|est|prob)\.\s*$", re.IGNORECASE
)
_ITEM = re.compile(r"\s*(?:[-*+\u2022]|\d+[.)])\s")
_TABLE_LINE = re.compile(r"[\s|:-]+")

# The names under which tools give chances and how often something was right.
_CHANCE_FIELD = re.compile(
    r"prob|chance|likelihood|odds|(?:right|gain|win|hit)_(?:share|rate)|base_rate"
)
_WAS_RIGHT = re.compile(r"\b(?:right|correct|accura\w+)\b", re.IGNORECASE)

# The person's own figure may be repeated to turn it down or to say that it is theirs.
_DENIES = re.compile(
    r"(?:n't|\bcannot|\bnot|\bno|\bnever|\bnothing|\bnone|\bwithout)\b"
    r"(?:(?!\b(?:but|doubt|only|just|less|below|under)\b)[^,;:])*$",
    re.IGNORECASE,
)
_THEIRS = re.compile(
    r"\byou (?:said|say|asked|mention\w*|gave|wrote|quoted|suggest\w*)\b"
    r"|\byour (?:figure|number)\b",
    re.IGNORECASE,
)
# "No better than 50%", "a chance of 50% or more".
_COMPARES = re.compile(r"\b(?:than|above|below|over|under|between|versus|vs)\.?\s*(?:an? )?$", re.I)
_OR_MORE = re.compile(r"\s*or (?:more|less|higher|lower|above|below)\b", re.IGNORECASE)


# What a research run holds of a model's own words: the question, and claims that were taken out,
# some because their figure is in no source.
_NO_PROOF = frozenset({"question", "removed"})


class ChanceGate:
    """Lets the model's text through sentence by sentence, without the chances it made up.

    ``results`` is the list that the turn adds to, so a sentence sees every result so far.
    """

    def __init__(
        self, question: str, history: Sequence[tuple[str, str]], results: Sequence[ToolResult]
    ) -> None:
        self._results = results
        # The chat so far is read once, not again for every sentence.
        asked = [question, *(text for role, text in history if role == "user")]
        self._asked_shares = [float(f[1]) for text in asked for f in _SHARE.finditer(text)]
        self._asked = [f.percent for text in asked for f in _in_text(text, every=True)]
        self._answered = [
            figure.percent
            for role, text in history
            # Answers from before this check existed may hold a figure that was only corrected.
            if role != "user" and "Correction: no tool here gave" not in text
            for figure in _in_text(text)
        ]
        self._held = ""
        self._lead = ""  # a sentence about a chance that hasn't given its figure yet
        self._header: list[str] = []  # of the table being written
        self._about_chance = asks_for_a_chance(question)
        self._follows = False  # the sentence before gave a chance
        self._withheld_last = False

    def take(self, text: str) -> str:
        """What may be sent now that ``text`` has come."""
        # Only the last mark already held can end a sentence with the new words. Looking no further
        # back keeps a very long sentence from holding up the server.
        seen = max(len(self._held.rstrip(" \t\"'\u201d\u2019)]*_")) - 1, 0)
        self._held += text
        out, start = "", 0
        for end in _SENTENCE_END.finditer(self._held, seen):
            tail = max(start, end.end() - 40)  # an abbreviation or a list number is short
            if end[0] != "\n" and _GOES_ON.search(self._held[tail : end.end()]):
                continue
            out += self._checked(self._held[start : end.end()])
            start = end.end()
        self._held = self._held[start:]
        return out

    def rest(self) -> str:
        """The last words, once no more will come before a tool runs or the answer ends."""
        held, self._held = self._held, ""
        return self._checked(held)

    def invents(self, text: str) -> bool:
        """Whether ``text``, which is no part of the answer, holds a chance that nothing gave.

        The person's own figure may stand here: an argument of a tool repeats what they asked.
        """
        return self._invents(text, "", theirs=True)

    def _checked(self, sentence: str) -> str:
        if not re.search(r"\w", sentence):
            if not _TABLE_LINE.fullmatch(sentence.strip() or "x"):
                self._header = []
            return sentence
        if sentence.lstrip().startswith("|"):
            return self._row(sentence)
        self._header = []
        # A list, or a table without outer bars, goes on under the sentence that leads it.
        listed = _ITEM.match(sentence) is not None or "|" in sentence
        follows, self._follows = self._follows, False
        if self._invents(sentence, self._lead, follows=follows):
            self._follows = True
            if not listed:
                self._lead = ""
            gap = sentence[len(sentence.rstrip()) :]
            said, self._withheld_last = "" if self._withheld_last else WITHHELD, True
            item = _ITEM.match(sentence)
            return f"{item[0] if item and said else ''}{said}{gap}"
        self._withheld_last = False
        self._follows = any(f.kind is Kind.CHANCE for f in figures(sentence, follows=follows))
        if TALKS_OF_CHANCE.search(sentence):
            self._about_chance = True
            if not any(figures(sentence)):
                self._lead = sentence
            elif not listed:
                self._lead = ""
        elif sentence.rstrip().endswith("?") and asks_for_a_chance(sentence):
            self._about_chance = True
        elif not listed:
            self._lead = ""
        return sentence

    def _row(self, row: str) -> str:
        """Each cell of a table is read together with the head of its column."""
        self._withheld_last = False
        cells = row.split("|")
        self._header = self._header or [""] * len(cells)
        beside = cells[1] if len(cells) > 1 else ""  # "| Chance of a gain | 82% |"
        for at, cell in enumerate(cells):
            head = self._header[at] if at < len(self._header) else ""
            leads = [text for text in (head, beside if at > 1 else "") if text.strip()]
            if any(self._invents(f"{lead.strip()}: {cell}", "") for lead in leads or [""]):
                cells[at] = f" {LEFT_OUT} "
        if not any(self._header):
            self._header = cells
        return "|".join(cells)

    def _invents(
        self, sentence: str, lead: str, *, follows: bool = False, theirs: bool = False
    ) -> bool:
        found = list(figures(sentence, lead, about_chance=self._about_chance, follows=follows))
        if not found:
            return False
        proof = _proof(self._results)
        chances = [*_chances(proof), *self._answered]
        numbers = [*_numbers(proof), *self._asked_shares]
        theirs = theirs or _THEIRS.search(plain(sentence)) is not None
        return any(
            not (
                any(figure.same(held) for held in chances)
                or (figure.kind is Kind.FIGURE and any(figure.same(n) for n in numbers))
                or (figure.parts is not None and set(figure.parts) <= _counts(self._results))
                or _no_claim(figure)
                or (
                    any(figure.same(a) for a in self._asked)
                    and (theirs or _DENIES.search(figure.before))
                )
            )
            for figure in found
        )


def missing_words(text: str, earlier: Sequence[str], results: Sequence[ToolResult]) -> list[str]:
    """Sentences to add to ``text``: a track record left out, and a chance no tool gave.

    The gate keeps such a chance out of an answer, so this only names one in a text that passed no
    gate. ``earlier`` is the question and the chat before it, whose figures the answer may repeat.
    """
    held = list(_numbers(_proof(results)))
    held += [float(f[1]) for part in earlier for f in _SHARE.finditer(part)] + [0, 50, 100]
    held += [figure.percent for part in earlier for figure in _in_text(part, every=True)]
    said_chances = list(_in_text(text))
    invented = [
        f"{figure.percent:.{figure.decimals}f}%"
        for figure in said_chances
        if not any(figure.same(h) for h in held)
        and not (figure.parts and set(figure.parts) <= _counts(results))
    ]
    words = []
    if invented:
        named = " and ".join(dict.fromkeys(invented))
        words.append(f"Correction: no tool here gave {named}. Please ignore that figure.")
    said = {float(number.replace(",", "")) for number in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}
    for result in results:
        for forecast in result.data.get("forecasts", []):
            chance = 100 * forecast["probability"]
            if "track_record" not in forecast or not (
                any(abs(float(f[1]) - chance) <= _half(f[1]) for f in _SHARE.finditer(text))
                or any(figure.same(chance) for figure in said_chances)
            ):
                continue
            counts = {forecast["past_forecasts"], forecast["past_right"]}
            short = not forecast["track_record_long_enough"]
            says_short = re.search(r"too short|no track record", text, re.IGNORECASE)
            if (short and not says_short) or (counts != {0} and not counts <= said):
                words.append(forecast["track_record"])
            if forecast["model_retired"] and "retired" not in text.lower():
                words.append(f"Model {forecast['model']} is retired.")
    return list(dict.fromkeys(words))


def _proof(results: Sequence[ToolResult]) -> list[dict[str, Any]]:
    """The results that can back a figure.

    A plan, a suggestion and the screener's search say back the words the model put in the call.
    """
    return [
        result.model_dump(mode="json")
        for result in results
        if not (
            result.data.keys() & {"plan", "proposal"}
            or (result.data.get("filters") or {}).get("text")
        )
    ]


def _half(figure: str) -> float:
    return 0.5 * 0.1 ** len(figure.partition(".")[2]) + 1e-9


def _no_claim(figure: Figure) -> bool:
    """ "Nothing is 100% sure" and "no better than 50%" give no chance of their own."""
    if figure.percent not in (0, 50, 100):
        return False
    if _DENIES.search(figure.before):
        return True
    compares = _COMPARES.search(figure.before) or _OR_MORE.match(figure.after)
    return figure.percent == 50 and compares is not None


def _in_text(text: str, *, every: bool = False) -> Iterator[Figure]:
    for sentence in _SENTENCE_END.split(text):
        yield from figures(sentence, about_chance=every)


def _counts(results: Sequence[ToolResult]) -> set[float]:
    """How many past forecasts there were and how many were right, for "71 out of 132"."""
    return {
        float(forecast[name])
        for result in results
        for forecast in result.data.get("forecasts", [])
        for name in ("past_forecasts", "past_right")
        if name in forecast
    }


def _chances(value: Any, field: str = "") -> Iterator[float]:
    """Every chance in a tool result, in percent: by its field's name, or by the words around it."""
    if isinstance(value, dict):
        for name, item in value.items():
            if name not in _NO_PROOF:
                yield from _chances(item, str(name))
    elif isinstance(value, list):
        for item in value:
            yield from _chances(item, field)
    elif isinstance(value, str):
        for sentence in _SENTENCE_END.split(value):
            if _WAS_RIGHT.search(sentence):
                yield from (float(found[1]) for found in _SHARE.finditer(sentence))
            yield from (f.percent for f in figures(sentence) if f.kind is Kind.CHANCE)
    elif type(value) in (int, float) and _CHANCE_FIELD.search(field):
        yield value * 100 if abs(value) <= 1 else value


def _numbers(value: Any) -> Iterator[float]:
    """Every share in a tool result, in percent. One may be kept as 0.57 or as 57."""
    if isinstance(value, dict):
        yield from _numbers([item for name, item in value.items() if name not in _NO_PROOF])
    elif isinstance(value, list):
        for item in value:
            yield from _numbers(item)
    elif isinstance(value, str):
        yield from (float(found[1]) for found in _SHARE.finditer(value))
    elif isinstance(value, float):
        yield from (abs(value) * 100, abs(value))
