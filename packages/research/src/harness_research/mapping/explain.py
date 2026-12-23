"""Which stocks today's headlines could touch and why, grouped so that a person can read it."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from harness.market import Instrument
from pydantic import BaseModel

from harness_research.guard import looks_like_instructions
from harness_research.mapping.exposures import Direction, Strength, load_exposures
from harness_research.mapping.impacts import NAMED, map_events
from harness_research.news import NewsItem

RULE_NOTE = "These links come from rules written by hand. They are not forecasts and not advice."
_MOST_STOCKS = 20
COULD: dict[Direction, str] = {
    1: "could help",
    -1: "could weigh on",
    0: "could bear either way on",
}


class EventLink(BaseModel):
    """One reason why an event could touch some stocks. All of its words are ours."""

    basis: Literal["rule"] = "rule"
    rule_ids: list[str]
    what: str
    reason: str
    direction: Direction  # 0 when unclear
    strength: Strength
    source: str | None  # where the reason comes from; null when the title only names the company
    stocks: list[str]
    stocks_total: int  # ``stocks`` is cut when a rule is about the whole market
    stocks_without_prices: list[str]  # named by a rule, but this app has no prices for them


class LinkedEvent(BaseModel):
    """A headline and its links. ``title`` and ``source`` are untrusted text."""

    id: str
    title: str
    source: str
    url: str | None
    country: str | None
    occurred_at: str | None
    links: list[EventLink]


def explain_events(
    items: Sequence[NewsItem], instruments: Sequence[Instrument], *, symbol: str | None = None
) -> list[LinkedEvent]:
    """The events that link to a stock, newest first, or only those that link to ``symbol``.

    Stocks that a rule names are included even when ``instruments`` lacks them. An item that reads
    like instructions is left out.
    """
    rules = {row.id: row for row in load_exposures()}
    here = {stock.symbol for stock in instruments}
    named = {row.stock for row in rules.values() if row.stock} - here
    stocks = [*instruments, *(Instrument(symbol=s, name="", sector="") for s in sorted(named))]
    if symbol is not None:
        stocks = [stock for stock in stocks if stock.symbol == symbol]
    safe = {i.id: i for i in items if not looks_like_instructions(f"{i.source}: {i.title}")}

    found: dict[str, dict[tuple[str, str, Direction, Strength], EventLink]] = {}
    for impact in map_events(list(safe.values()), stocks):
        rule = rules.get(impact.rule_id)
        stock = impact.instrument_id
        if stock not in here and (rule is None or rule.stock != stock):
            continue
        # The path of a bare name repeats words of the title, so say it in our own.
        what = impact.path[0] if rule else "the title names the company"
        reason = rule.reason if rule else "news about the company itself"
        link = found.setdefault(impact.event_id, {}).setdefault(
            (what, reason, impact.direction, impact.strength),
            EventLink(
                rule_ids=[],
                what=what,
                reason=reason,
                direction=impact.direction,
                strength=impact.strength,
                source=rule.source if rule else None,
                stocks=[],
                stocks_total=0,
                stocks_without_prices=[],
            ),
        )
        if impact.rule_id not in link.rule_ids:
            link.rule_ids.append(impact.rule_id)
        (link.stocks if stock in here else link.stocks_without_prices).append(stock)

    out = []
    for event_id, links in found.items():
        for link in links.values():
            link.stocks_total = len(link.stocks)
            link.stocks = sorted(link.stocks)[:_MOST_STOCKS]
        item = safe[event_id]
        out.append(
            LinkedEvent(
                **item.model_dump(
                    include={"id", "title", "source", "url", "country", "occurred_at"}
                ),
                links=list(links.values()),
            )
        )
    return sorted(out, key=lambda event: event.occurred_at or "", reverse=True)


def rule_lines(items: Sequence[NewsItem], stock: Instrument) -> dict[str, list[str]]:
    """What the rules say about ``stock``, by item id: a sentence for each link, in our words."""
    rules = {row.id: row for row in load_exposures()}
    out: dict[str, list[str]] = {}
    for impact in map_events(items, [stock]):
        if impact.rule_id != NAMED:
            out.setdefault(impact.event_id, []).append(
                f"Rule-based link, not a forecast: {impact.path[0]} {COULD[impact.direction]} "
                f"{stock.symbol}: {rules[impact.rule_id].reason} "
                f"(rule {impact.rule_id}, strength {impact.strength})."
            )
    return out
