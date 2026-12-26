"""The double-entry ledger behind a paper account.

Accounts are ``cash``, ``charges``, ``realised``, ``capital`` and ``position:<SYMBOL>`` (at cost).
A debit is positive and a credit negative, so every entry sums to zero, and so does the ledger.
An entry is in one currency, and each currency has its own balance of every account. So the ledger
sums to zero for each of them alone, and nothing here turns one into another. What was saved without
a currency is in rupees, and rupees are still saved that way.
Entries are only ever added. A mistake is put right by a further entry. Each fill has its own id,
and booking the same fill again adds nothing.

A long-lived account would grow without end, so entries from past sessions beyond ``KEEP_ENTRIES``
are carried into the opening balances. Each was already handed out in an event, which is where the
full history lives. The ids of their fills stay, so an old fill can't be booked again either.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from harness.domain import RUPEES, CurrencyMismatch, Money
from harness.money import ZERO, money
from harness.orders import Side

KEEP_ENTRIES = 250
POSITION = "position:"
Postings = dict[str, Decimal]


class UnbalancedEntry(ValueError):
    """The postings don't sum to zero, or aren't whole paise."""


def fill_id(order_id: str, filled_before: int) -> str:
    """The id of the fill an order gets after ``filled_before`` of its shares were filled."""
    return f"{order_id}:{filled_before}"


@dataclass(frozen=True, slots=True)
class Fill:
    order_id: str
    symbol: str
    side: Side
    quantity: int
    price: Decimal
    charges: Decimal
    fill_id: str
    """The same for every report of this fill, and for no other fill in the account."""
    currency: str = RUPEES
    """Of the price and the charges."""

    def postings(self, held: int, cost: Decimal) -> Postings:
        """The entry for this fill, given the holding just before it."""
        value = self.price * self.quantity
        if self.side == "BUY":
            postings = {POSITION + self.symbol: value, "cash": -value - self.charges}
        else:
            released = money(cost * self.quantity / held)
            postings = {
                POSITION + self.symbol: -released,
                "cash": value - self.charges,
                "realised": released - value,
            }
        return {**postings, "charges": self.charges}


@dataclass(frozen=True, slots=True)
class Entry:
    sequence: int
    at: datetime
    session: date
    postings: Postings
    kind: Literal["FILL", "CORRECTION", "SPLIT", "RESET", "GRANT"]
    """A GRANT is the first cash in a currency, for an account that was there before its market."""
    fill: Fill | None = None
    operator: str | None = None
    reason: str | None = None
    symbol: str | None = None
    """For a SPLIT or a RESET, the stock and how many shares it added (or removed)."""
    shares: int = 0
    currency: str = RUPEES
    """Of every posting."""

    def to_state(self) -> dict[str, Any]:
        f = self.fill
        split = {} if self.symbol is None else {"symbol": self.symbol, "shares": self.shares}
        return {
            **split,
            **_named(self.currency),
            "sequence": self.sequence,
            "at": self.at.isoformat(),
            "session": self.session.isoformat(),
            "kind": self.kind,
            "postings": {k: str(v) for k, v in self.postings.items()},
            "fill": None
            if f is None
            else {
                "order_id": f.order_id,
                "symbol": f.symbol,
                "side": f.side,
                "quantity": f.quantity,
                "price": str(f.price),
                "charges": str(f.charges),
                "fill_id": f.fill_id,
                **_named(f.currency),
            },
            "operator": self.operator,
            "reason": self.reason,
        }

    @classmethod
    def from_state(cls, saved: Mapping[str, Any]) -> Entry:
        f = saved["fill"]
        fill = None
        if f is not None:
            f = {**f, "price": Decimal(f["price"]), "charges": Decimal(f["charges"])}
            # Entries saved before fills had ids: each order then filled whole, in one fill.
            f.setdefault("fill_id", fill_id(f["order_id"], 0))
            fill = Fill(**f)
        return cls(
            sequence=saved["sequence"],
            at=datetime.fromisoformat(saved["at"]),
            session=date.fromisoformat(saved["session"]),
            postings={k: Decimal(v) for k, v in saved["postings"].items()},
            kind=saved["kind"],
            fill=fill,
            operator=saved["operator"],
            reason=saved["reason"],
            symbol=saved.get("symbol"),
            shares=saved.get("shares", 0),
            currency=saved.get("currency", RUPEES),
        )


def _named(currency: str) -> dict[str, str]:
    """Left out for rupees, so that they are saved as they were before there was another."""
    return {} if currency == RUPEES else {"currency": currency}


@dataclass(slots=True)
class Balances:
    """A balance for every ledger account, and the shares behind each position."""

    accounts: Postings = field(default_factory=dict)
    """In rupees."""
    shares: dict[str, int] = field(default_factory=dict)
    others: dict[str, Postings] = field(default_factory=dict)
    """The accounts in every other currency, by its code."""

    @property
    def currencies(self) -> tuple[str, ...]:
        return (RUPEES, *self.others)

    def of(self, currency: str) -> Postings:
        return self.accounts if currency == RUPEES else self.others.setdefault(currency, {})

    def get(self, account: str, currency: str = RUPEES) -> Decimal:
        accounts = self.accounts if currency == RUPEES else self.others.get(currency, {})
        return accounts.get(account, ZERO)

    def apply(self, entry: Entry) -> None:
        accounts = self.of(entry.currency)
        for account, amount in entry.postings.items():
            accounts[account] = accounts.get(account, ZERO) + amount
        symbol, change = entry.symbol, entry.shares
        if (f := entry.fill) is not None:
            symbol, change = f.symbol, f.quantity if f.side == "BUY" else -f.quantity
        if symbol is not None:
            self.shares[symbol] = self.shares.get(symbol, 0) + change
            if self.shares[symbol] == 0 and accounts.get(POSITION + symbol, ZERO) == 0:
                del self.shares[symbol]
                accounts.pop(POSITION + symbol, None)

    def copy(self) -> Balances:
        others = {currency: dict(accounts) for currency, accounts in self.others.items()}
        return Balances(dict(self.accounts), dict(self.shares), others)


@dataclass(slots=True)
class Ledger:
    opening: Balances
    opening_bought: dict[str, int] = field(default_factory=dict)
    """Shares in the opening balance bought in ``opening_session``, so not yet settled then."""
    opening_session: date | None = None
    folded: int = 0
    # shortcut: this list only grows, move it to the database's unique key once fills are stored
    folded_fills: list[str] = field(default_factory=list)
    """Ids of the fills in folded entries. Those folded before fills had ids are missing."""
    _entries: list[Entry] = field(default_factory=list)

    @classmethod
    def start(cls, capital: Decimal, others: Mapping[str, Decimal] | None = None) -> Ledger:
        """``capital`` is in rupees, and ``others`` is what it has in other currencies."""
        opening = Balances({"cash": capital, "capital": -capital})
        for currency, amount in (others or {}).items():
            opening.of(currency).update({"cash": amount, "capital": -amount})
        return cls(opening)

    @property
    def entries(self) -> tuple[Entry, ...]:
        return tuple(self._entries)

    @property
    def next_sequence(self) -> int:
        return self.folded + len(self._entries) + 1

    def has_fill(self, fill_id: str) -> bool:
        return fill_id in self.folded_fills or self._find(fill_id) is not None

    def _find(self, fill_id: str) -> Fill | None:
        fills = (e.fill for e in self._entries if e.fill is not None)
        return next((f for f in fills if f.fill_id == fill_id), None)

    def post(self, entry: Entry) -> bool:
        """Add ``entry``. False, with nothing changed, if its fill is already booked."""
        if (f := entry.fill) is not None and self.has_fill(f.fill_id):
            if self._find(f.fill_id) not in (f, None):
                raise ValueError(f"fill {f.fill_id} is already booked with other details")
            return False
        if entry.sequence != self.next_sequence:
            raise ValueError(f"entry {entry.sequence} is out of order")
        if f is not None and f.currency != entry.currency:
            raise CurrencyMismatch(
                f"entry {entry.sequence} is in {entry.currency}, and its fill in {f.currency}"
            )
        if sum(entry.postings.values(), ZERO) != 0:
            raise UnbalancedEntry(f"entry {entry.sequence} doesn't sum to zero")
        if any(v != money(v) for v in entry.postings.values()):
            raise UnbalancedEntry(f"entry {entry.sequence} isn't in whole paise")
        for amount in entry.postings.values():
            Money(amount, entry.currency)  # refuses one that says it is in another currency
        self._entries.append(entry)
        return True

    def fold(self, session: date, keep: int = KEEP_ENTRIES) -> None:
        """Carry the oldest entries into the opening balances, but none from ``session``."""
        count = 0
        for entry in self._entries[: max(len(self._entries) - keep, 0)]:
            if entry.session >= session:
                break
            self.opening.apply(entry)
            if entry.fill is not None:
                self.folded_fills.append(entry.fill.fill_id)
            count += 1
        del self._entries[:count]
        self.folded += count

    def replay(self) -> tuple[Balances, list[str]]:
        """Balances worked out again from the fills, with a sentence for each entry that's wrong."""
        balances, problems = self.opening.copy(), []
        for currency in balances.currencies:
            if sum(balances.of(currency).values(), ZERO) != 0:
                name = "" if currency == RUPEES else f" in {currency}"
                problems.append(f"The opening balances{name} don't sum to zero.")
        seen = set(self.folded_fills)
        for place, entry in enumerate(self._entries, start=self.folded + 1):
            if entry.sequence != place:
                problems.append(f"Entry {place} is missing or out of order.")
            if sum(entry.postings.values(), ZERO) != 0:
                problems.append(f"Entry {entry.sequence} doesn't sum to zero.")
            f = entry.fill
            if f is not None:
                if f.fill_id in seen:
                    problems.append(f"Entry {entry.sequence} books fill {f.fill_id} again.")
                seen.add(f.fill_id)
                held = balances.shares.get(f.symbol, 0)
                if f.side == "SELL" and held < f.quantity:
                    problems.append(f"Entry {entry.sequence} sells more {f.symbol} than was held.")
                elif f.currency != entry.currency:
                    problems.append(f"Entry {entry.sequence} isn't in the currency of its fill.")
                elif entry.postings != f.postings(
                    held, balances.get(POSITION + f.symbol, entry.currency)
                ):
                    problems.append(f"Entry {entry.sequence} doesn't match its fill.")
            balances.apply(entry)
        problems += [f"It holds {n} {s} shares." for s, n in balances.shares.items() if n <= 0]
        return balances, problems

    def bought_in(self, session: date) -> dict[str, int]:
        bought = dict(self.opening_bought) if self.opening_session == session else {}
        for entry in self._entries:
            f = entry.fill
            if f is not None and f.side == "BUY" and entry.session == session:
                bought[f.symbol] = bought.get(f.symbol, 0) + f.quantity
            elif entry.kind == "RESET" and entry.symbol is not None:
                bought.pop(entry.symbol, None)
        return bought

    def to_state(self) -> dict[str, Any]:
        others = {
            currency: {k: str(v) for k, v in accounts.items()}
            for currency, accounts in self.opening.others.items()
        }
        return {
            "opening": {
                **({"others": others} if others else {}),
                "accounts": {k: str(v) for k, v in self.opening.accounts.items()},
                "shares": dict(self.opening.shares),
                "bought": dict(self.opening_bought),
                "session": self.opening_session.isoformat() if self.opening_session else None,
            },
            "folded": self.folded,
            "folded_fills": list(self.folded_fills),
            "entries": [e.to_state() for e in self._entries],
        }

    @classmethod
    def from_state(cls, saved: Mapping[str, Any]) -> Ledger:
        opening = saved["opening"]
        return cls(
            opening=Balances(
                {k: Decimal(v) for k, v in opening["accounts"].items()},
                dict(opening["shares"]),
                {
                    currency: {k: Decimal(v) for k, v in accounts.items()}
                    for currency, accounts in opening.get("others", {}).items()
                },
            ),
            opening_bought=dict(opening["bought"]),
            opening_session=date.fromisoformat(opening["session"]) if opening["session"] else None,
            folded=saved["folded"],
            folded_fills=list(saved.get("folded_fills", [])),
            _entries=[Entry.from_state(e) for e in saved["entries"]],
        )


__all__ = [
    "POSITION",
    "Balances",
    "Entry",
    "Fill",
    "Ledger",
    "Postings",
    "UnbalancedEntry",
    "fill_id",
]
