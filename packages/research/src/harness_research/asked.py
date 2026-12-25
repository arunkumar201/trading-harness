"""Whether the person's own message asks to start or stop research.

The chat model may be talked into something by text it read, so permission never comes from its
words. It comes from a plain command in what the person typed: "research INFY", "can you analyse
TCS and INFY", "stop the research". A question, a condition or a negation gives none.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from harness.tools import ToolError

from harness_research.india import NSE_LARGE_CAPS

# Quoted text and what follows "Summarise this:" are material, not the person asking.
_MATERIAL = re.compile(r"\"[^\"]*\"|“[^”]*”|`[^`]*`|(?m:^\s*>.*$)|(?s::(?=\s|$).*)")
_SENTENCE = re.compile(r"([^.!?;\n]+)([.!?;\n]?)")
_CLAUSE = re.compile(r",|\band\s+then\b|\bthen\b|\band\b")
_LEAD = re.compile(
    r"^\s*(?:(?:please|pls|kindly|now|also|just|ok|okay|yes|yeah|hey|hi|hello|so|"
    r"go ahead and|go ahead|let'?s|i want to|i want you to|i'?d like to|i'?d like you to|"
    r"i would like to|i would like you to|(?P<polite>can you|could you|will you|would you))\s+)*"
)
_START = re.compile(
    r"(?:(?:start|run|do|begin|launch|kick off)\s+(?:(?:a|an|the|some|new|fresh|another|deep|"
    r"full|committee)\s+){0,3}(?:research|analysis|deep[- ]?dive)\b"
    r"|(?:start|begin)\s+(?:researching|analy[sz]ing)\b"
    r"|(?:research|analy[sz]e|investigate|deep[- ]?dive)\b(?!\s+(?:report|result|status|run|plan)))"
)
_STOP = re.compile(
    r"(?:cancel|stop|abort|kill)\s+(?:(?:the|that|this|my|all|current|running)\s+)*"
    r"(?:[\w&-]+\s+)?(?:research(?:ing)?|analysis)\b"
)
# A word like this before the command turns it into something other than a request.
_VOID = re.compile(
    r"\b(if|when|whenever|unless|once|until|whether|suppose|imagine|pretend|never|not|no|"
    r"without|cannot|said|says|told|article|headline|translate)\b|n't\b|\bdont\b"
)
_RUN_ID = re.compile(r"\b[0-9a-f]{32}\b")
_WORD = re.compile(r"[\w&'-]+")


def _stocks(text: str, names: Mapping[str, str]) -> set[str]:
    """The stocks ``text`` names, by symbol, company name or a known alias."""
    padded = f" {' '.join(_WORD.findall(text.lower()))} "
    found = set()
    for symbol, name in names.items():
        plain = re.sub(r"\(demo\)|\b(?:ltd|limited)\b\.?", " ", name.lower())
        others = NSE_LARGE_CAPS.get(symbol, ("", ()))[1]
        for phrase in (symbol, plain, *others):
            words = " ".join(_WORD.findall(phrase.lower()))
            if words and f" {words} " in padded:
                found.add(symbol)
    return found


@dataclass(slots=True)
class Permission:
    """What one message allows: one start for each stock it names, and one cancel."""

    names: Mapping[str, str]
    starts: set[str] = field(default_factory=set)
    cancel: bool = False
    run_ids: frozenset[str] = frozenset()
    committee: bool = False
    """Whether the person asked for the dearer kind of research."""

    def take(self, tool: str, arguments: Mapping[str, Any]) -> Callable[[], None]:
        """Use up the permission for this call, or raise ``ToolError``.

        Returns how to give it back, for a call that then fails and may be tried again.
        """
        if tool == "start_research":
            if arguments.get("depth") == "committee" and not self.committee:
                raise ToolError("Nothing was started. The person has to ask for the committee.")
            asked = str(arguments.get("symbol", "")).strip().upper()
            symbol = asked if asked in self.starts else None
            if symbol is None:
                named = _stocks(asked, self.names) & self.starts
                symbol = named.pop() if len(named) == 1 else None
            if symbol is not None:
                self.starts.remove(symbol)
                return lambda: self.starts.add(symbol)
            raise ToolError(
                "Nothing was started. Ask for it in your own words, naming the stock, "
                'for example "research SYMBOL".'
            )
        run_id = str(arguments.get("run_id", ""))
        if (
            tool == "cancel_research"
            and self.cancel
            and (not self.run_ids or run_id in self.run_ids)
        ):
            self.cancel = False

            def give_back() -> None:
                self.cancel = True

            return give_back
        raise ToolError(
            'Nothing was stopped. Ask for it in your own words, for example "stop the research".'
        )


def read_permission(message: str, names: Mapping[str, str]) -> Permission:
    """``names`` maps each symbol with prices to its company name."""
    permission = Permission(
        names,
        run_ids=frozenset(_RUN_ID.findall(message.lower())),
        committee="committee" in message.lower(),
    )
    command, _, rest = message.strip().partition(" ")
    if command.lower() == "/research":
        permission.starts = {rest.split()[0].upper()} if rest.split() else set()
        return permission
    if command.lower() == "/stop":
        permission.cancel = True
        return permission
    own = _MATERIAL.sub(" ", message).lower().replace("\u2019", "'")
    for sentence, end in _SENTENCE.findall(own):
        before = ""
        for clause in _CLAUSE.split(sentence):
            lead = _LEAD.match(clause)
            body = clause[lead.end() :] if lead else clause
            polite = lead is not None and lead["polite"] is not None
            if not _VOID.search(before) and (end != "?" or polite or "can you" in before):
                if _START.match(body):
                    permission.starts |= _stocks(sentence, names)
                if _STOP.match(body):
                    permission.cancel = True
            before += clause + " "
    return permission
