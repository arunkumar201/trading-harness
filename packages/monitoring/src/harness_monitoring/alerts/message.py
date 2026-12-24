"""A person's own words for an alert, with ``{{placeholders}}`` that are filled in when it fires.

Filled in once, by plain text replacement: a value that looks like a placeholder stays text.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from ..notify.outbox import clean_text

MAX_RENDERED = 1_000

_PLACEHOLDER = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
_ALWAYS = frozenset({"name", "time", "timenow"})
_OF_INSTRUMENT = frozenset({"ticker", "exchange"})
_OF_TRIGGER: Mapping[str, frozenset[str]] = {
    "price_level": frozenset({"price", "close", "level"}),
    "percent_move": frozenset({"price", "close", "change"}),
    "volume_jump": frozenset({"volume", "interval"}),
    "indicator": frozenset({"price", "close", "value", "interval"}),
}


def check_message(text: str, trigger: str, *, has_level: bool, has_instrument: bool) -> None:
    """Refuse a placeholder that this alert could never fill in."""
    known = _ALWAYS | _OF_TRIGGER.get(trigger, frozenset())
    if has_level:
        known |= {"level"}
    if has_instrument:
        known |= _OF_INSTRUMENT
    unknown = sorted({name for name in _PLACEHOLDER.findall(text) if name not in known})
    if unknown:
        raise ValueError(
            f"this alert can't fill in {', '.join(f'{{{{{name}}}}}' for name in unknown)};"
            f" it knows {', '.join(sorted(known))}"
        )


def fill_in(
    text: str,
    *,
    name: str,
    instrument_id: str | None,
    figures: Mapping[str, Any],
    market_at: datetime,
    now: datetime,
) -> str:
    """The message for one firing. ``figures`` are those that the check saw."""
    exchange, _, ticker = (instrument_id or "").partition(":")
    price = figures.get("price", figures.get("close", ""))
    values = {
        "name": name,
        "ticker": ticker,
        "exchange": exchange,
        "price": price,
        "close": price,
        "level": figures.get("level", ""),
        "value": figures.get("value", ""),
        "change": figures.get("move_pct", ""),
        "volume": figures.get("volume", ""),
        "interval": figures.get("interval", ""),
        "time": _utc(market_at),
        "timenow": _utc(now),
    }
    filled = _PLACEHOLDER.sub(lambda match: str(values.get(match[1], match[0])), text)
    return clean_text(filled, MAX_RENDERED)


def _utc(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
