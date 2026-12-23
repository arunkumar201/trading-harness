"""The price researcher: how one stock's price and volume have behaved."""

from __future__ import annotations

import itertools
import math
from datetime import date

from harness_research.agents.base import Desk, Specialist, issues, source
from harness_research.checkpoint import Findings

# A look-back of so many sessions, its name, and the most calendar days it may really span.
_LOOK_BACKS = ((5, "week", 11), (21, "month", 45), (63, "3 months", 130), (252, "year", 500))


async def gather(desk: Desk) -> Findings:
    result = await desk.bars(desk.symbol)
    bars = result.data["bars"]
    meta = result.data["meta"]
    closes = [float(b["close"]) for b in bars]
    days = [date.fromisoformat(b["date"]) for b in bars]
    last, symbol = bars[-1], desk.symbol
    warnings = issues(meta)
    lines = [f"{symbol} closed at ₹{closes[-1]:,.2f} on {last['date']}."]
    # Unadjusted prices jump at a split, so a change or a swing worked out from them is wrong.
    adjusted = bool(meta.get("adjusted"))
    if adjusted:
        for sessions, label, span in _LOOK_BACKS:
            if len(closes) <= sessions:
                continue
            since = days[-1 - sessions]
            if (days[-1] - since).days > span:
                warnings.append(f"{symbol} has gaps in trading, so the past {label} is left out.")
                continue
            change = (closes[-1] / closes[-1 - sessions] - 1) * 100
            lines.append(f"{symbol} changed {change:+.1f}% over the past {label}, since {since}.")
    else:
        warnings.append(f"Prices of {symbol} are not adjusted, so changes over time are left out.")
    year = bars[-252:]
    high = max(float(b["high"]) for b in year)
    low = min(float(b["low"]) for b in year)
    if adjusted:
        lines.append(
            f"Over the last {len(year)} sessions {symbol} traded between ₹{low:,.2f} "
            f"and ₹{high:,.2f}."
        )
        recent = closes[-64:]
        moves = [b / a - 1 for a, b in itertools.pairwise(recent) if a > 0]
        if len(moves) > 1:
            mean = sum(moves) / len(moves)
            spread = math.sqrt(sum((m - mean) ** 2 for m in moves) / (len(moves) - 1))
            lines.append(f"Yearly volatility from recent daily moves is {spread * 1587.45:.1f}%.")
    volumes = [int(b["volume"]) for b in bars[-21:-1]]
    if volumes and (usual := sum(volumes) / len(volumes)) > 0:
        ratio = int(last["volume"]) / usual
        lines.append(f"Volume on {last['date']} was {ratio:.1f} times its 20 session average.")
    return Findings(
        sources=[source(result, "price-1", f"Daily prices of {symbol}", lines)],
        warnings=warnings,
    )


PRICE = Specialist("price", "price.v1", frozenset({"get_price_history"}), gather)
