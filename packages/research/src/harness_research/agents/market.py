"""The market researcher: one stock against its sector and the whole market on the newest day."""

from __future__ import annotations

from harness_research.agents.base import Desk, Specialist, issues, source
from harness_research.checkpoint import Findings


async def gather(desk: Desk) -> Findings:
    result = await desk.tool("get_market_overview", {})
    data = result.data
    breadth = data["breadth"]
    day = data["meta"]["as_of"]
    lines = [f"On {day}, {breadth['advances']} stocks rose and {breadth['declines']} fell."]
    sector = next((i.sector for i in await desk.instruments() if i.symbol == desk.symbol), "")
    for row in data["sectors"]:
        if sector and row["sector"] == sector:
            lines.append(
                f"The {sector} sector, which holds {desk.symbol}, moved "
                f"{row['change_pct']:+.2f}% on {day}."
            )
    return Findings(
        sources=[source(result, "market-1", f"The market on {day}", lines)],
        warnings=issues(data["meta"]),
    )


MARKET = Specialist(
    "market", "market.v1", frozenset({"get_market_overview", "list_instruments"}), gather
)
