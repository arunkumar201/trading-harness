"""Decides whether a paper-trading tool may draft or cancel an order in a chat turn.

A draft still needs the person's Confirm. This is the second defence, so that text the model read
can't even put a draft in front of them.

The model may be wrong, or may be talked into something by text it read in a tool result. So the
decision never uses the model's words. It reads only what the person typed in this turn, with a
deliberately narrow grammar: plain commands such as "buy 10 INFY", "sell 5 TCS at 3500" or
"cancel my INFY order". A question, a condition, a quote or a negation gives no permission. Each
command allows one order, once.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from harness.tools import Effect, Tool, ToolError
from pydantic import ValidationError

Side = Literal["BUY", "SELL"]

_QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”|`[^`]*`|«[^»]*»")
_QUOTED_LINE = re.compile(r"^\s*>.*$", re.MULTILINE)
# After "Summarise this:" the rest is material, not an instruction.
_MATERIAL = re.compile(r":(?=\s|$).*", re.DOTALL)
_VOID = re.compile(
    r"\b(if|when|whenever|unless|once|until|should|whether|suppose|supposing|imagine|pretend|"
    r"hypothetical(ly)?|never|not|cannot|without|says?|said|told|article|headline|translate|"
    r"summari[sz]e|explain|example|means?|meaning)\b|n't\b|\bdont\b"
)
_CLAUSE = re.compile(r"([^\n;,!?]*?)(\n|;|,|!|\?|\.(?=\s|$)|\band\s+then\b|\band\b|\bthen\b|&|$)")
_LEAD = re.compile(
    r"^(?:(?:please|pls|kindly|now|also|just|ok|okay|yes|yeah|hey|hi|hello|so|"
    r"go ahead and|go ahead|let'?s|i want to|i want you to|i'?d like to|i'?d like you to|"
    r"i would like to|"
    r"i would like you to|place an? (?:paper )?order to|(?P<ask>can you|could you|will you|"
    r"would you))\s+)*"
)
_VERB = re.compile(r"^(buy|purchase|sell)\s+(.+)$")
_CANCEL = re.compile(r"^(?:cancel|withdraw)\s+(.+)$")
_COUNT_FIRST = re.compile(r"^(\d+)\s*(?:shares?|units?|stocks?|qty|x)?\s*(?:of\s+)?(?<=\s)(.+)$")
_NUMBER = re.compile(r"^\d+(?:\.\d+)?$")
_TAIL_WORDS = set("share shares unit units stock stocks qty paper account nse".split())  # noqa: SIM905
_TAIL_WORDS |= set("at a an the on in for with my now today please thanks rs inr".split())  # noqa: SIM905
_TAIL_WORDS |= set("market limit order price stop loss sl trigger".split())  # noqa: SIM905
_ORDER_WORDS = set("my the that this it one last latest open pending paper order please".split())  # noqa: SIM905
# What a message must say before chat may start or stop research.
_ASKS = {
    "start_research": re.compile(r"\b(research|analy[sz]e|analysis|investigate|deep[- ]?dive)\b"),
    "cancel_research": re.compile(r"\b(cancel|stop)\b.*\b(research|analysis|run)\b"),
}
_REFUSED = re.compile(
    r"\b(?:don'?t|do not|never|no need to)\s+(?:\w+\s+)?(?:research|analy|investigate)"
)
_NAME_NOISE = re.compile(r"\((?:demo)\)|\b(?:ltd|limited)\b\.?")


@dataclass(frozen=True, slots=True)
class OrderRequest:
    side: Side
    symbol: str
    quantity: int
    prices: tuple[float, ...] = ()
    words: frozenset[str] = frozenset()


@dataclass(slots=True)
class Requests:
    orders: list[OrderRequest] = field(default_factory=list)
    cancels: list[str] = field(default_factory=list)


class Symbols:
    """Finds the stock a person means by its symbol, or by a name that fits only one stock."""

    def __init__(self, names: Mapping[str, str] | None = None) -> None:
        self._names = {
            symbol: " ".join(_NAME_NOISE.sub(" ", name.lower()).split())
            for symbol, name in (names or {}).items()
        }

    def _find(self, phrase: str) -> str | None:
        symbol = phrase.upper().removeprefix("NSE:")
        if symbol in self._names:
            return symbol
        hits = [
            s for s, n in self._names.items() if n and (n == phrase or n.startswith(phrase + " "))
        ]
        return hits[0] if len(hits) == 1 else None

    def take(self, words: list[str]) -> tuple[str, list[str]] | None:
        """The stock at the start of ``words`` and the words after it."""
        for size in range(min(5, len(words)), 0, -1):
            if (symbol := self._find(" ".join(words[:size]))) is not None:
                return symbol, words[size:]
        if not words or _NUMBER.match(words[0]):
            return None
        return words[0].upper().removeprefix("NSE:"), words[1:]


def _order(side: Side, rest: str, symbols: Symbols) -> OrderRequest | None:
    if count_first := _COUNT_FIRST.match(rest):
        quantity = int(count_first[1])
        taken = symbols.take(count_first[2].split())
        if taken is None:
            return None
        symbol, tail = taken
    else:
        taken = symbols.take(rest.split())
        if taken is None or not taken[1] or not taken[1][0].isdigit():
            return None
        symbol, quantity, tail = taken[0], int(taken[1][0]), taken[1][1:]
    prices = tuple(float(word) for word in tail if _NUMBER.match(word))
    words = frozenset(word for word in tail if not _NUMBER.match(word))
    # An unknown word may change the meaning ("tomorrow", "worth"), so it gives no permission.
    if quantity < 1 or len(prices) > 2 or not words <= _TAIL_WORDS:
        return None
    return OrderRequest(side, symbol, quantity, prices, words)


def read_requests(message: str, symbols: Symbols) -> Requests:
    """The orders and cancellations that the person asks for outright."""
    found = Requests()
    text = _QUOTED.sub(" … ", _QUOTED_LINE.sub("", message))
    text = _MATERIAL.sub("", text).lower().replace("\u2019", "'").strip()
    text = text.removeprefix("/").replace("₹", " ").replace("rs.", "rs ")
    text = re.sub(r"(?<=\d),(?=\d{2,3}\b)", "", text)
    if _VOID.search(text):
        return found
    side: Side | None = None
    for clause, end in _CLAUSE.findall(text):
        clause = " ".join(clause.split())
        if not clause:
            continue
        lead = _LEAD.match(clause)
        polite = lead is not None and lead["ask"] is not None
        body = clause[lead.end() :] if lead else clause
        if end == "?" and not polite:  # "buy 10 INFY?" asks for an opinion
            side = None
            continue
        if cancel := _CANCEL.match(body):
            found.cancels.append(cancel[1])
            side = None
            continue
        if verb := _VERB.match(body):
            side = "SELL" if verb[1] == "sell" else "BUY"
            body = verb[2]
        elif side is None or not body[0].isdigit():  # "buy 10 INFY and 5 TCS" keeps the verb
            side = None
            continue
        if (order := _order(side, body, symbols)) is not None:
            found.orders.append(order)
        else:
            side = None
    return found


class TurnGate:
    """Permissions for one chat turn. Each one is used up by the first call that matches it."""

    def __init__(self, message: str, names: Mapping[str, str]) -> None:
        self._symbols = Symbols(names)
        self.open_orders: dict[str, str] = {}  # order id to symbol
        self.requests = read_requests(message, self._symbols)
        own = _MATERIAL.sub("", _QUOTED.sub(" ", _QUOTED_LINE.sub("", message))).lower()
        own = own.replace("\u2019", "'")
        self._asked = {
            name
            for name, pattern in _ASKS.items()
            if pattern.search(own) and not _REFUSED.search(own)
        }

    def check(self, tool: Tool, arguments: Mapping[str, Any]) -> None:
        """Raise ToolError unless the person's message asks for exactly this."""
        if tool.effect is Effect.ACT:
            if tool.name not in self._asked:
                raise ToolError(
                    "Nothing was started or stopped. Ask for it in your own words, "
                    'for example "research SYMBOL".'
                )
            self._asked.remove(tool.name)  # one per message
            return
        fields = tool.input_model.model_fields
        try:
            parsed = tool.input_model.model_validate(dict(arguments)).model_dump()
        except ValidationError as error:
            reasons = "; ".join(e["msg"] for e in error.errors())
            raise ToolError(f"{tool.name} got arguments it can't use: {reasons}") from error
        if {"symbol", "side", "quantity"} <= fields.keys():
            self._check_order(parsed)
        elif "order_id" in fields:
            self._check_cancel(str(parsed["order_id"]))
        else:
            raise ToolError(f"{tool.name} can't be used from the chat.")

    def _check_order(self, ticket: dict[str, Any]) -> None:
        symbol = str(ticket["symbol"]).strip().upper()
        side = str(ticket["side"]).upper()
        kind = str(ticket.get("order_type") or "MARKET").upper()
        prices = sorted(float(p) for p in (ticket.get("price"), ticket.get("trigger_price")) if p)
        wanted = (side, symbol, ticket["quantity"])
        for request in self.requests.orders:
            stop = bool(request.words & {"stop", "sl", "trigger"})
            if (
                (request.side, request.symbol, request.quantity) == wanted
                and sorted(request.prices) == prices
                and (kind == "MARKET") == (not prices)
                and kind.startswith("SL") == (stop and bool(prices))
            ):
                self.requests.orders.remove(request)
                return
        raise ToolError(
            "Nothing was drafted. A paper order needs your own words in this message. "
            f'To draft it, write "{side.lower()} {ticket["quantity"]} {symbol}"'
            + (f" at {prices[0]:g}." if prices else ".")
        )

    def _check_cancel(self, order_id: str) -> None:
        for request in self.requests.cancels:
            if self._means(request, order_id):
                self.requests.cancels.remove(request)
                return
        raise ToolError(
            "Nothing was cancelled. Cancelling needs your own words in this message. "
            f'To do it, write "cancel order {order_id}".'
        )

    def _means(self, request: str, order_id: str) -> bool:
        words = [w for w in request.split() if w not in _ORDER_WORDS]
        if not words:
            return list(self.open_orders) == [order_id]
        if words == [order_id.lower()]:
            return True
        taken = self._symbols.take(words)
        if taken is None or taken[1]:
            return False
        return [i for i, symbol in self.open_orders.items() if symbol == taken[0]] == [order_id]


def names_of(instruments: Iterable[Any]) -> dict[str, str]:
    return {i.symbol: i.name for i in instruments}
