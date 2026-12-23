"""Slash commands. They call the same tools as the agent, with no language model involved."""

from __future__ import annotations

import re
import uuid

from harness.tools import ToolRegistry, ToolResult
from harness_research.guard import strip_links
from harness_research.mapping import COULD, LinkedEvent

from harness_api.chat.turn import Call, Turn

HELP = """Commands you can use:

- `/market` the market today
- `/quote SYMBOL` the newest price. `quote SYMBOL` works too
- `/price SYMBOL` recent prices
- `/forecast SYMBOL` the newest forecast, with how often such forecasts were right
- `/backtest momentum` test a strategy (`momentum`, `mean_reversion` or `equal_weight`)
- `/replay momentum` the same strategies, order by order through the paper account's rules
- `/portfolio` your paper account
- `/buy SYMBOL 10` and `/sell SYMBOL 10` draft a paper order. You confirm it on the card.
  It fills at a later session's close. Add `limit 1500` for a limit order
- `/cancel ORDER_ID` cancel an open paper order
- `/news` world events
- `/impacts` which stocks the headlines could touch and why. Add a symbol for one stock
- `/analyze SYMBOL` live technical reading of one stock
- `/scan` the watched stocks ranked by that reading
- `/research SYMBOL` research a stock, `/report ID` reads it, `/stop ID` stops it
- `/services` what is connected
- `/help` this list"""

_NO_ARGUMENT = {
    "market": "get_market_overview",
    "portfolio": "get_paper_account",
    "news": "get_world_events",
    "scan": "scan_live_analysis",
}
COMMANDS = frozenset(
    [
        *_NO_ARGUMENT,
        "analyze",
        "impacts",
        "price",
        "quote",
        "forecast",
        "backtest",
        "replay",
        "research",
        "report",
        "stop",
        "buy",
        "sell",
        "cancel",
        "services",
        "help",
    ]
)


_PLAIN_QUOTE = re.compile(r"quote\s+(\S+)", re.IGNORECASE)


def is_command(message: str) -> bool:
    return message.startswith("/") and message[1:].split(maxsplit=1)[:1] != []


async def run_command(turn: Turn) -> None:
    if plain := _PLAIN_QUOTE.fullmatch(turn.message.strip()):
        await _call(turn, "get_quote", {"symbol": plain[1].upper()})
        return
    if not is_command(turn.message):
        turn.say(
            "Free-text chat needs a Gemini key (`GEMINI_API_KEY`), and none is set. "
            "Commands work without it.\n\n" + HELP
        )
        return
    name, _, rest = turn.message[1:].strip().partition(" ")
    name, rest = name.lower(), rest.strip()
    if name == "help":
        turn.say(HELP)
    elif name == "services":
        turn.say(await _services(turn.runner.registry))
    elif name in _NO_ARGUMENT:
        await _call(turn, _NO_ARGUMENT[name], {})
    elif name == "price":
        if rest:
            await _call(turn, "get_price_history", {"symbol": rest.split()[0].upper()})
        else:
            turn.say("Which stock? For example `/price SYMBOL`.")
    elif name == "quote":
        if rest:
            await _call(turn, "get_quote", {"symbol": rest.split()[0].upper()})
        else:
            turn.say("Which stock? For example `/quote SYMBOL`.")
    elif name == "forecast":
        if rest:
            await _call(turn, "get_stock_forecast", {"symbol": rest.split()[0].upper()})
        else:
            turn.say("Which stock? For example `/forecast SYMBOL`.")
    elif name == "analyze":
        if rest:
            await _call(turn, "get_live_analysis", {"symbol": rest.split()[0].upper()})
        else:
            turn.say("Which stock? For example `/analyze SYMBOL`.")
    elif name == "research":
        if rest:
            symbol, _, question = rest.partition(" ")
            await _call(turn, "start_research", {"symbol": symbol, "question": question})
        else:
            turn.say("Which stock? For example `/research SYMBOL`.")
    elif name == "report":
        if rest:
            await _report(turn, rest.split()[0])
        else:
            turn.say("Which run? For example `/report ID`.")
    elif name == "impacts":
        await _impacts(turn, rest.split()[0] if rest else None)
    elif name == "stop":
        if rest:
            await _call(turn, "cancel_research", {"run_id": rest.split()[0]})
        else:
            turn.say("Which run? For example `/stop ID`.")
    elif name in ("backtest", "replay"):
        strategy = rest.split()[0].lower().replace("-", "_") if rest else "momentum"
        tool = "run_backtest" if name == "backtest" else "replay_backtest"
        await _call(turn, tool, {"strategy": strategy})
    elif name in ("buy", "sell"):
        await _order(turn, name)
    elif name == "cancel":
        if rest:
            await _call(turn, "cancel_paper_order", {"order_id": rest.split()[0]})
        else:
            turn.say("Which order? For example `/cancel ORDER_ID`. `/portfolio` lists them.")
    else:
        turn.say(f"There is no `/{name[:30]}` command.\n\n{HELP}")


async def _report(turn: Turn, run_id: str) -> None:
    (outcome,) = await turn.run_all(
        [Call(uuid.uuid4().hex, "get_research_report", {"run_id": run_id})]
    )
    if not isinstance(outcome, ToolResult):
        turn.say(str(outcome))
        return
    parts = [describe(outcome)]
    for side, heading in (("for", "For"), ("against", "Against"), ("neutral", "Other facts")):
        lines = [
            f"- {claim['text']} [{', '.join(claim['sources'])}] "
            f"({'opinion, ' if claim['opinion'] else ''}{claim['confidence']} confidence)"
            for claim in outcome.data.get("claims", [])
            if claim["side"] == side
        ]
        if lines:
            parts.append("\n".join([f"**{heading}**", "", *lines]))
    if points := outcome.data.get("points_to_weigh"):
        parts.append("\n".join(["**Points to weigh**", "", *(f"- {point}" for point in points)]))
    turn.say("\n\n".join(parts))


async def _impacts(turn: Turn, symbol: str | None) -> None:
    arguments = {"symbol": symbol} if symbol else {}
    (outcome,) = await turn.run_all([Call(uuid.uuid4().hex, "get_event_impacts", arguments)])
    if not isinstance(outcome, ToolResult):
        turn.say(str(outcome))
        return
    lines = []
    for event in map(LinkedEvent.model_validate, outcome.data["events"]):
        lines.append(f"- {strip_links(event.title)} ({strip_links(event.source)})")
        for link in event.links:
            stocks = ", ".join(link.stocks)
            if more := link.stocks_total - len(link.stocks):
                stocks += f" and {more} more"
            if link.stocks_without_prices:
                others = ", ".join(link.stocks_without_prices)
                stocks += f"{'; ' if stocks else ''}{others} (no prices here)"
            lines.append(f"  - {link.what} {COULD[link.direction]} {stocks}: {link.reason}")
    turn.say("\n\n".join(filter(None, [describe(outcome), "\n".join(lines)])))


async def _order(turn: Turn, side: str) -> None:
    orders = turn.gate.orders
    if len(orders) != 1 or orders[0].words & {"stop", "sl", "trigger"} or len(orders[0].prices) > 1:
        turn.say(f"Write it as `/{side} SYMBOL 10`, or `/{side} SYMBOL 10 limit 1500`.")
        return
    order = orders[0]
    arguments: dict[str, object] = {
        "symbol": order.symbol,
        "side": order.side,
        "quantity": order.quantity,
    }
    if order.prices:
        arguments |= {"order_type": "LIMIT", "price": order.prices[0]}
    await _call(turn, "draft_paper_order", arguments)


async def _call(turn: Turn, tool: str, arguments: dict[str, object]) -> None:
    (outcome,) = await turn.run_all([Call(uuid.uuid4().hex, tool, arguments)])
    turn.say(describe(outcome) if isinstance(outcome, ToolResult) else str(outcome))


def describe(result: ToolResult) -> str:
    origin = f"Source: {result.source}" + (f", as of {result.as_of}" if result.as_of else "")
    demo = " This is synthetic demo data." if result.synthetic else ""
    return f"{result.summary}\n\n{origin}.{demo}"


async def _services(registry: ToolRegistry) -> str:
    lines = [f"- **{s.title}**: {s.health.value}. {s.detail}" for s in await registry.statuses()]
    return "\n".join(["Connected services:", "", *lines, "", "Live trading is off."])
