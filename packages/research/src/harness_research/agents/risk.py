"""The risk researcher: only what weighs against the stock. It never sets a size or a limit."""

from __future__ import annotations

import itertools

from harness_research.agents.base import Desk, Specialist, issues, source
from harness_research.checkpoint import Findings


async def gather(desk: Desk) -> Findings:
    result = await desk.bars(desk.symbol)
    symbol = desk.symbol
    out = Findings(
        warnings=issues(result.data["meta"]),
        unknown=[f"How {symbol} would do in a fall worse than any in the sessions studied."],
    )
    closes = [(b["date"], float(b["close"])) for b in result.data["bars"][-252:]]
    # Without adjusted prices a split looks like a crash.
    if not result.data["meta"].get("adjusted") or len(closes) < 2:
        out.warnings.append(f"The falls of {symbol} could not be worked out from its prices.")
        return out
    moves = [(day, now / was - 1) for (_, was), (day, now) in itertools.pairwise(closes)]
    falls = sum(move < 0 for _, move in moves)
    lines = [f"{symbol} closed lower on {falls} of the last {len(moves)} sessions."]

    high = start = end = closes[0]
    deepest = 0.0
    for close in closes:
        high = max(high, close, key=lambda c: c[1])
        fall = 1 - close[1] / high[1]
        if fall > deepest:
            deepest, start, end = fall, high, close
    if deepest:
        lines.append(
            f"The deepest fall of {symbol} in that time was {deepest * 100:.1f}%, from "
            f"₹{start[1]:,.2f} on {start[0]} to ₹{end[1]:,.2f} on {end[0]}."
        )
    if closes[-1][1] < high[1]:
        below = (1 - closes[-1][1] / high[1]) * 100
        lines.append(f"{symbol} is {below:.1f}% below its highest close of that time.")
    worst_day, worst = min(moves, key=lambda m: m[1])
    if worst < 0:
        lines.append(f"{symbol} fell most in a day on {worst_day}, by {-worst * 100:.1f}%.")
    out.sources.append(source(result, "risk-1", f"Falls of {symbol}", lines))
    return out


RISK = Specialist("risk", "risk.v1", frozenset({"get_price_history"}), gather)
