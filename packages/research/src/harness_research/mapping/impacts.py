"""Turns events into the stocks they can affect, each with its reason and evidence."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol

from harness.market import Instrument
from pydantic import BaseModel

from harness_research.india import NSE_LARGE_CAPS
from harness_research.mapping.exposures import (
    MARKET,
    Direction,
    Exposure,
    Factor,
    Strength,
    load_exposures,
)
from harness_research.mapping.factors import moves
from harness_research.news import NewsItem, match_news


class Event(Protocol):
    """Anything with these three fields, such as a ``NewsItem``. ``title`` is untrusted text."""

    @property
    def id(self) -> str: ...
    @property
    def title(self) -> str: ...
    @property
    def country(self) -> str | None: ...


class EventImpact(BaseModel):
    """How one event bears on one stock. An explanation, never an order or a probability."""

    event_id: str
    instrument_id: str
    path: list[str]
    direction: Direction  # 0 when unclear
    strength: Strength
    rule_id: str
    evidence: list[str]  # ids of the event and of the exposure row


_FACTOR_NAMES: dict[Factor, tuple[str, str]] = {
    "crude_oil": ("crude oil up", "crude oil down"),
    "usd_inr": ("rupee weaker", "rupee stronger"),
    "us_rates": ("US rates up", "US rates down"),
    "monsoon": ("good monsoon", "weak monsoon"),
    "steel": ("steel prices up", "steel prices down"),
    "gold": ("gold prices up", "gold prices down"),
}


_SIGN: dict[int, Direction] = {-1: -1, 0: 0, 1: 1}


def _row_for(rows: Sequence[Exposure], stock: Instrument) -> Exposure | None:
    """The closest row: the stock's own, then its sector's, then the whole market's."""
    sector = (stock.sector.strip() or NSE_LARGE_CAPS.get(stock.symbol, ("",))[0]).casefold()
    for matches in (
        lambda row: row.stock == stock.symbol,
        lambda row: bool(sector) and (row.sector or "").casefold() == sector,
        lambda row: row.sector == MARKET,
    ):
        if found := next(filter(matches, rows), None):
            return found
    return None


def map_events(
    events: Sequence[Event],
    instruments: Sequence[Instrument],
    *,
    exposures: Sequence[Exposure] | None = None,
    aliases: Mapping[str, Sequence[str]] | None = None,
) -> list[EventImpact]:
    """The impacts of ``events`` on ``instruments``.

    A stock is linked through the exposure table, or because the title names the company. A name
    alone says nothing about the direction. When unsure, there is no impact.
    """
    rows = load_exposures() if exposures is None else exposures
    by_factor: dict[Factor, list[Exposure]] = {}
    for exposure in rows:
        by_factor.setdefault(exposure.factor, []).append(exposure)

    items = [NewsItem(id=e.id, title=e.title, country=e.country, source="event") for e in events]
    named = {
        (m.item_id, m.symbol): m.reason
        for m in match_news(items, instruments, aliases=aliases)
        if m.level == "company"
    }

    out: list[EventImpact] = []
    for event in items:
        found = moves(event.title, event.country)
        for stock in instruments:
            linked = False
            for factor, move in found.items():
                row = _row_for(by_factor.get(factor, []), stock)
                if row is None:
                    continue
                linked = True
                # With no clear move, name the factor without saying which way it went.
                label = _FACTOR_NAMES[factor][move < 0] if move else factor.replace("_", " ")
                out.append(
                    EventImpact(
                        event_id=event.id,
                        instrument_id=stock.symbol,
                        path=[label, row.reason, stock.symbol],
                        direction=_SIGN[move * row.direction],
                        strength=row.strength,
                        rule_id=row.id,
                        evidence=[event.id, row.id],
                    )
                )
            if not linked and (reason := named.get((event.id, stock.symbol))):
                out.append(
                    EventImpact(
                        event_id=event.id,
                        instrument_id=stock.symbol,
                        path=[reason, stock.symbol],
                        direction=0,
                        strength="low",
                        rule_id="named-in-title",
                        evidence=[event.id],
                    )
                )
    return out
