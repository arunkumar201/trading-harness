"""Decides whether a paper-trading tool may draft or cancel an order in a chat turn.

A draft still needs the person's Confirm. This is the second defence, so that text the model read
can't even put a draft in front of them.

The model may be wrong, or may be talked into something by text it read in a tool result. So the
decision never uses the model's words. It reads only what the person typed in this turn, with a
deliberately narrow grammar: plain commands such as "buy 10 INFY" or "sell 5 TCS at 3500". A
question, a condition, a quote or a negation gives no permission. Each command allows one order,
once.

A cancel has no Confirm step, so words never allow it: only the typed command ``/cancel ORDER_ID``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from harness.market import INDEX
from harness.tools import Effect, Tool, ToolError
from harness_research.asked import read_permission
from pydantic import ValidationError

from harness_api.chat.proposals import ASKED_FOR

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
_CANCEL_COMMAND = re.compile(r"/cancel\s+(\S+)")
_COUNT_FIRST = re.compile(r"^(\d+)\s*(?:shares?|units?|stocks?|qty|x)?\s*(?:of\s+)?(?<=\s)(.+)$")
_NUMBER = re.compile(r"^\d+(?:\.\d+)?$")
_TAIL_WORDS = set("share shares unit units stock stocks qty paper account nse".split())  # noqa: SIM905
_TAIL_WORDS |= set("at a an the on in for with my now today please thanks rs inr".split())  # noqa: SIM905
_TAIL_WORDS |= set("market limit order price stop loss sl trigger".split())  # noqa: SIM905
_NAME_NOISE = re.compile(r"\((?:demo)\)|\b(?:ltd|limited)\b\.?")


@dataclass(frozen=True, slots=True)
class OrderRequest:
    side: Side
    symbol: str
    quantity: int
    prices: tuple[float, ...] = ()
    words: frozenset[str] = frozenset()


class Symbols:
    """Finds the stock a person means by its symbol, or by a name that fits only one stock."""

    def __init__(self, names: Mapping[str, str] | None = None) -> None:
        self._names = {
            symbol: " ".join(_NAME_NOISE.sub(" ", name.lower()).split())
            for symbol, name in (names or {}).items()
        }
        # A company's name alone means its NSE listing.
        self._companies = {s: n for s, n in self._names.items() if not s.startswith("BSE:")}

    def _find(self, phrase: str) -> str | None:
        symbol = phrase.upper().removeprefix("NSE:")
        if symbol.endswith(" BSE"):  # as the app writes it: ZELQORA BSE
            symbol = f"BSE:{symbol.removesuffix(' BSE')}"
        if symbol in self._names:
            return symbol
        if symbol.endswith(" INDEX"):  # the paper account then says why not
            return f"{INDEX}{symbol.removesuffix(' INDEX')}"
        hits = [
            s
            for s, n in self._companies.items()
            if n and (n == phrase or n.startswith(phrase + " "))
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


def read_orders(message: str, symbols: Symbols) -> list[OrderRequest]:
    """The orders that the person asks for outright."""
    found: list[OrderRequest] = []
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
        if verb := _VERB.match(body):
            side = "SELL" if verb[1] == "sell" else "BUY"
            body = verb[2]
        elif side is None or not body[0].isdigit():  # "buy 10 INFY and 5 TCS" keeps the verb
            side = None
            continue
        if (order := _order(side, body, symbols)) is not None:
            found.append(order)
        else:
            side = None
    return found


class TurnGate:
    """Permissions for one chat turn. Each one is used up by the first call that matches it."""

    def __init__(self, message: str, names: Mapping[str, str]) -> None:
        self.orders = read_orders(message, Symbols(names))
        command = _CANCEL_COMMAND.fullmatch(message.strip())
        self._cancel = command[1] if command else None
        self._research = read_permission(message, names)
        self._message = message
        self.names = names

    @property
    def research(self) -> frozenset[str]:
        """The stocks that the person asks to have researched."""
        return frozenset(self._research.starts)

    def guards(self, tool: Tool) -> bool:
        """Whether the person's own words have to ask for this tool."""
        return tool.effect is not Effect.READ or tool.name in ASKED_FOR

    def check(self, tool: Tool, arguments: Mapping[str, Any]) -> Callable[[], None] | None:
        """Raise ToolError unless the person's message asks for exactly this.

        For research, returns how to give the permission back if the call then fails.
        """
        if (words := ASKED_FOR.get(tool.name)) is not None:
            if words.search(self._message) is None:
                raise ToolError("Nothing was suggested. The person has to ask for it first.")
            return None
        if tool.effect is Effect.ACT:
            return self._research.take(tool.name, arguments)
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
        return None

    def _check_order(self, ticket: dict[str, Any]) -> None:
        symbol = str(ticket["symbol"]).strip().upper()
        side = str(ticket["side"]).upper()
        kind = str(ticket.get("order_type") or "MARKET").upper()
        prices = sorted(float(p) for p in (ticket.get("price"), ticket.get("trigger_price")) if p)
        wanted = (side, symbol, ticket["quantity"])
        for request in self.orders:
            stop = bool(request.words & {"stop", "sl", "trigger"})
            if (
                (request.side, request.symbol, request.quantity) == wanted
                and sorted(request.prices) == prices
                and (kind == "MARKET") == (not prices)
                and kind.startswith("SL") == (stop and bool(prices))
            ):
                self.orders.remove(request)
                return
        raise ToolError(
            "Nothing was drafted. A paper order needs your own words in this message. "
            f'To draft it, write "{side.lower()} {ticket["quantity"]} {symbol}"'
            + (f" at {prices[0]:g}." if prices else ".")
        )

    def _check_cancel(self, order_id: str) -> None:
        if order_id != self._cancel:
            raise ToolError(
                "Nothing was cancelled. To cancel it, type "
                f'"/cancel {order_id}", or press Cancel on the order.'
            )
        self._cancel = None


def names_of(instruments: Iterable[Any]) -> dict[str, str]:
    return {i.symbol: i.name for i in instruments}
