"""The company researcher: what the company is, its accounts, and how it did beside its peers."""

from __future__ import annotations

from statistics import median

from harness.tools import ToolError

from harness_research.agents.accounts import gather_accounts
from harness_research.agents.base import ACCOUNTS_TOOL, Desk, Specialist, issues, source
from harness_research.checkpoint import Answer, Findings
from harness_research.guard import looks_like_instructions

MAX_PEERS = 4
SESSIONS = 63  # about 3 months


def _change(result: Answer) -> tuple[str, float] | None:
    """The first day and the change in percent. None for a short history or unadjusted prices."""
    bars = result.data["bars"]
    if len(bars) <= SESSIONS or not result.data["meta"].get("adjusted"):
        return None
    first, last = bars[-1 - SESSIONS], bars[-1]
    return first["date"], (float(last["close"]) / float(first["close"]) - 1) * 100


async def gather(desk: Desk) -> Findings:
    symbol = desk.symbol
    listed = await desk.tool("list_instruments", {"limit": 5000})
    stocks = await desk.instruments()
    stock = next(i for i in stocks if i.symbol == symbol)
    out = Findings(
        warnings=issues(listed.data["meta"]),
        unknown=["Orders in hand and who owns the shares: this app has no source."],
    )
    peers = [i.symbol for i in stocks if i.sector == stock.sector != "" and i.symbol != symbol]
    name, sector = stock.name or symbol, stock.sector
    if looks_like_instructions(f"{name}: {sector}"):
        out.warnings.append(
            f"The name and sector of {symbol} were left out because they read like instructions "
            "to an AI."
        )
        name = symbol
        sector = ""
    lines = [f"{symbol} is {name}, listed on {stock.exchange}."]
    if sector:
        lines.append(f"Its sector is {sector}, with {len(peers)} other stocks here.")
    else:
        out.unknown.append(f"The sector of {symbol}, so it was not set beside its peers.")
    out.sources.append(source(listed, "company-1", f"What {symbol} is", lines))
    accounts = await gather_accounts(desk, peers[:MAX_PEERS])
    out.sources += accounts.sources
    out.warnings += accounts.warnings
    out.unknown = accounts.unknown + out.unknown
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
    "company",
    "company.v2",
    frozenset({"list_instruments", "get_price_history", ACCOUNTS_TOOL}),
    gather,
)
