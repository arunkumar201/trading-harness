"""The company researcher: what the company is, and how its stock did beside its peers.

shortcut: it reads no company accounts. Add them here when the app has a tool that reads results.
"""

from __future__ import annotations

from collections.abc import Sequence
from statistics import median

from harness.market import Instrument
from harness.tools import ToolError

from harness_research.agents.base import Desk, Specialist, issues, source
from harness_research.checkpoint import Answer, Findings

MAX_PEERS = 4
SESSIONS = 63  # about 3 months


def _change(result: Answer) -> tuple[str, float] | None:
    """The first day and the change in percent. None for a short history or unadjusted prices."""
    bars = result.data["bars"]
    if len(bars) <= SESSIONS or not result.data["meta"].get("adjusted"):
        return None
    first, last = bars[-1 - SESSIONS], bars[-1]
    return first["date"], (float(last["close"]) / float(first["close"]) - 1) * 100


def peers_of(stocks: Sequence[Instrument], symbol: str) -> list[str]:
    """The other stocks of its sector, in the order of the list. None for an unknown sector."""
    sector = next(i.sector for i in stocks if i.symbol == symbol)
    return [i.symbol for i in stocks if i.sector == sector != "" and i.symbol != symbol]


async def gather(desk: Desk) -> Findings:
    symbol = desk.symbol
    listed = await desk.tool("list_instruments", {"limit": 5000})
    stocks = await desk.instruments()
    stock = next(i for i in stocks if i.symbol == symbol)
    out = Findings(
        warnings=issues(listed.data["meta"]),
        unknown=["Results, debt, orders in hand and who owns the shares: this app has no source."],
    )
    peers = peers_of(stocks, symbol)
    # A price file may carry the symbol as the name. "IRFC is IRFC" tells nobody anything.
    name = stock.name if stock.name.strip().upper() != symbol else ""
    lines = [f"{symbol} is {name}, listed on {stock.exchange}."] if name else []
    if stock.sector:
        lines.append(
            f"The sector of {symbol} is {stock.sector}, with {len(peers)} other stocks here."
        )
    else:
        out.unknown.append(f"The sector of {symbol}, so it was not set beside its peers.")
    if lines:
        out.sources.append(source(listed, "company-1", f"What {symbol} is", lines))
    if not peers:
        return out

    own = await desk.bars(symbol)
    mine = _change(own)
    theirs: dict[str, float] = {}
    for peer in peers[:MAX_PEERS]:
        try:
            change = _change(await desk.bars(peer))
        except ToolError:
            continue  # a peer with no prices is left out, not a reason to stop
        if mine and change and change[0] == mine[0]:
            theirs[peer] = change[1]
    if not mine or not theirs:
        out.warnings.append(f"{symbol} could not be set beside its peers.")
        return out
    # Rounded before the lead is worked out, so the three figures add up as shown.
    since, changed = mine[0], round(mine[1], 1)
    middle = round(median(theirs.values()), 1)
    lines = [
        f"{symbol} changed {changed:+.1f}% since {since}.",
        f"The median change of its peers {', '.join(theirs)} was {middle:+.1f}% since {since}.",
        f"{symbol} did {'better' if changed >= middle else 'worse'} than that median "
        f"by {abs(changed - middle):.1f}%.",
    ]
    out.sources.append(source(own, "company-2", f"{symbol} beside its peers", lines))
    return out


COMPANY = Specialist(
    "company", "company.v1", frozenset({"list_instruments", "get_price_history"}), gather
)
