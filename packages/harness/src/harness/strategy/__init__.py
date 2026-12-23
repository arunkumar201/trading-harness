"""What a strategy is given and what it may say. Shared code turns its signals into orders.

A strategy names the stocks it wants. It never sets a share count or places an order, so it can't
skip the sizing in :mod:`harness.construction` or the checks in :mod:`harness.risk`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from harness.money import money
from harness.paper import AccountSnapshot
from harness.strategy.bars import BarView, LaterBar


@dataclass(frozen=True, slots=True)
class Signal:
    """The strategy wants to hold ``symbol``. Long only."""

    symbol: str
    strength: float = 1.0
    """How much it is wanted next to the others. Only some sizing rules read it."""


@dataclass(frozen=True, slots=True)
class PortfolioView:
    """What the account holds now, as a strategy sees it."""

    equity: Decimal
    cash: Decimal
    quantities: Mapping[str, int]
    """Shares held, by symbol."""

    @classmethod
    def of(cls, snapshot: AccountSnapshot) -> PortfolioView:
        return cls(
            equity=money(snapshot.equity),
            cash=money(snapshot.cash),
            quantities={p.symbol: p.quantity for p in snapshot.positions},
        )


class Strategy(Protocol):
    """A strategy that remembers something between sessions also has ``to_state()``, returning
    plain JSON values, and ``restore(state)``, so that a paper job can be restarted.
    """

    @property
    def id(self) -> str:
        """Marks its orders, so that the account can pause this strategy alone."""
        ...

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal] | None:
        """Every stock to hold from now on, asked after a session closes.

        ``None`` means leave the portfolio alone. A stock left out of the list is sold, so an empty
        list sells everything.
        """
        ...


__all__ = ["BarView", "LaterBar", "PortfolioView", "Signal", "Strategy"]
