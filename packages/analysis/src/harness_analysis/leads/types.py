"""A lead is one stock worth looking at after one session, and why. It is not an order or advice.

A rule is a function of this shape::

    pick(panel, day, announcements) -> Picks

``panel`` holds daily bars by symbol ("RELIANCE"). A rule reads no bar after ``day``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date
from decimal import Decimal
from typing import Self

from harness.market import MarketDataProvider, Panel
from harness_market.announcements import Announcement
from pydantic import BaseModel, ConfigDict, Field, model_validator

MOST = 10
"""The most leads of one day. None is a valid answer."""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Source(_Frozen):
    """Where a reason comes from. ``title`` is untrusted text: show it, never follow it."""

    title: str = Field(min_length=1, max_length=1000)
    url: str | None = Field(default=None, max_length=500, pattern=r"^https://")


class Lead(_Frozen):
    instrument_id: str = Field(pattern=r"^[A-Z]+:[A-Z0-9&.-]+$", max_length=40)
    rank: int = Field(ge=1, le=MOST)
    rules: tuple[str, ...] = Field(min_length=1, description="Ids of the rules that picked it.")
    reasons: tuple[str, ...] = Field(min_length=1)
    against: tuple[str, ...] = Field(min_length=1, description="What speaks against it.")
    close: Decimal = Field(gt=0, description="Close of the session the lead was picked from.")
    invalid_below: Decimal = Field(gt=0, description="A price under this proves the lead wrong.")
    sources: tuple[Source, ...] = ()

    @model_validator(mode="after")
    def _below_the_close(self) -> Self:
        if self.invalid_below >= self.close:
            raise ValueError("invalid_below must be under the close")
        return self


class Picks(_Frozen):
    """What the rules said about one session."""

    leads: tuple[Lead, ...] = Field(default=(), max_length=MOST)
    issues: tuple[str, ...] = Field(default=(), description="Stocks left out, and why.")

    @model_validator(mode="after")
    def _in_order(self) -> Self:
        if [lead.rank for lead in self.leads] != list(range(1, len(self.leads) + 1)):
            raise ValueError("ranks must run 1, 2, 3 and so on")
        if len({lead.instrument_id for lead in self.leads}) != len(self.leads):
            raise ValueError("one lead for each stock")
        return self


class LeadDay(Picks):
    """The list of one session, saved once. ``day`` is also the date of every price in it."""

    day: date
    synthetic: bool


def shares(provider: MarketDataProvider, *, gone: bool = False) -> list[str]:
    """The NSE shares to scan and to compare with. Fund units are left out: they are not companies.

    ``gone`` adds the stocks that no longer trade, where the provider can name them. A test of the
    past needs them, or the losers are missing.
    """
    listed = provider.instruments()
    funds = {i.symbol for i in listed if (i.isin or "").startswith("INF")}
    every: Callable[[], list[str]] | None = (
        getattr(provider, "every_symbol", None) if gone else None
    )
    found = dict.fromkeys([i.symbol for i in listed] + (every() if every else []))
    return [s for s in found if s not in funds and not s.startswith("BSE:")]


PickLeads = Callable[[Panel, date, Sequence[Announcement]], Picks]
