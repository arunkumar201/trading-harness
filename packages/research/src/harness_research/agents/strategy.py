"""The strategy researcher: what one simple rule made on this stock and its peers, after costs.

It runs one quick backtest over the days that the other researchers read. A person's plan counts
it like any other backtest. shortcut: one rule with fixed settings. Trying several and showing the
best would only find luck.
"""

from __future__ import annotations

from harness_research.agents.base import Desk, Specialist, issues, source
from harness_research.agents.company import MAX_PEERS, peers_of
from harness_research.checkpoint import Findings

LOOKBACK, REBALANCE = 126, 21  # sessions: half a year to rank by, and a month to hold


async def gather(desk: Desk) -> Findings:
    symbol = desk.symbol
    prices = await desk.bars(symbol)
    # An unadjusted split looks like a crash, and a rule that ranks by past prices would trade it.
    if not prices.data["meta"].get("adjusted"):
        said = f"Prices of {symbol} are not adjusted, so no strategy was tested on them."
        return Findings(warnings=[*issues(prices.data["meta"]), said])

    group = [symbol, *peers_of(await desk.instruments(), symbol)[:MAX_PEERS]]
    alone = len(group) == 1
    held = max(len(group) // 2, 1)
    tested = await desk.tool(
        "run_backtest",
        {
            "strategy": "equal_weight" if alone else "momentum",
            "symbols": group,
            "start": prices.data["bars"][0]["date"],
            "lookback": LOOKBACK,
            "top_n": held,
            "rebalance_days": REBALANCE,
        },
    )
    run = tested.data
    limits = ["It is a quick estimate, in parts of shares and without risk limits."]
    limits += run["warnings"]
    capital = run["spec"]["initial_capital"]
    first, last = run["equity"][0], run["equity"][-1]
    between = f"from {first['date']} to {last['date']}"
    # Rounded before the lead is worked out, so the three figures add up as shown.
    made = round((last["net"] / capital - 1) * 100, 1)
    if alone:
        rule = f"Buying {symbol} and keeping it"
        lines = [f"{rule} returned {made:+.1f}% after costs {between}."]
    else:
        rule = (
            f"A momentum strategy, which every {REBALANCE} sessions takes the {held} of "
            f"{', '.join(group)} that rose most over {LOOKBACK} sessions,"
        )
        usual = round((last["benchmark"] / capital - 1) * 100, 1)
        lines = [
            f"{rule} returned {made:+.1f}% after costs {between}.",
            f"That strategy did {'better' if made >= usual else 'worse'} by "
            f"{abs(made - usual):.1f}% than keeping all {len(group)} stocks in equal parts, which "
            f"returned {usual:+.1f}% after costs.",
        ]
    closes = {b["date"]: float(b["close"]) for b in prices.data["bars"]}
    if not alone and first["date"] in closes and last["date"] in closes:
        change = (closes[last["date"]] / closes[first["date"]] - 1) * 100
        lines.append(f"{symbol} itself changed {change:+.1f}% {between}, before any costs.")
    fall = abs(run["metrics"]["net_max_drawdown"]) * 100
    lines += [
        "The charges and slippage of that strategy came to "
        f"₹{run['metrics']['total_cost_inr']:,.0f} on ₹{capital:,.0f} of imagined money.",
        f"The deepest fall of that strategy was {fall:.1f}% after costs.",
        # Also in the source, so that the model and the reviewer weigh the result with them.
        *(f"A limit of this test: {warning[:500]}" for warning in limits),
    ]
    return Findings(
        sources=[source(tested, "strategy-1", f"A strategy tested on {symbol}", lines)],
        warnings=[f"Backtest: {warning}" for warning in limits],
    )


STRATEGY = Specialist(
    "strategy",
    "strategy.v1",
    frozenset({"get_price_history", "list_instruments", "run_backtest"}),
    gather,
)
