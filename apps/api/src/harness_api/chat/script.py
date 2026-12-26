"""Answers a plain question with no language model: fixed rules pick the tools and word the result.

Every figure comes from a tool result of this turn. Text that strangers wrote, such as a headline,
is never repeated in the answer. The app shows it on the card of its tool, as plain text.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from typing import Any

from harness.domain import RUPEES
from harness.tools import ToolResult

from harness_api.chat.gate import OrderRequest
from harness_api.chat.glossary import meaning
from harness_api.chat.plain import READING, amount, check, day, moment, percent, rupees, spell, tidy
from harness_api.chat.turn import Call, Turn
from harness_api.chat.understand import Request, read_requests

NO_MODEL = (
    "No AI model is connected, so I answer with fixed rules over this app's own data. "
    "Whoever runs this server can connect one and turn on AI chat for free conversation."
)
CAN_ASK = """Things you can ask in plain words:

- **Market**: "How is the market today?", "Which stocks look strongest?", "Suggest 5 stocks"
- **Daily leads**: "What are today's leads and why?", "How did past leads do?"
- **Forecasts**: "Which stocks does the model expect to rise?"
- **One sector**: "Show me bank stocks"
- **One stock**: "What speaks for and against SYMBOL?", "Is there a forecast for SYMBOL?"
- **Compare**: "Compare SYMBOL and OTHER"
- **Your account**: "How is my portfolio doing?"
- **A term**: "What is RSI?"
- **Work for you**: "Research SYMBOL", "Backtest momentum and mean reversion"
- **Changes you confirm on a card**: "Buy 10 SYMBOL", "Alert me when SYMBOL goes above 120", \
"Add SYMBOL to my watchlist", "Remember that I only trade large companies"

Type `/` to see short commands."""
_STAGES = {
    "active": "The model is in use.",
    "shadow": "The model is on trial and not proven, so don't rely on it.",
    "candidate": "The model is not in use, so don't rely on it.",
    "retired": "The model is retired, so don't rely on it.",
}
NOT_ADVICE = "This describes past prices. It is not a forecast or advice."

# These answers hold no price, so an age or a mark of sample data would be about nothing.
_NO_FIGURES = frozenset(
    ("research", "research_runs", "alert", "alerts", "watchlist", "memory", "cancel", "services")
)

Results = dict[str, list[ToolResult]]


async def answer(turn: Turn, earlier: Sequence[str]) -> None:
    """One paragraph or more for each thing asked, then once how old the figures are."""
    figures: list[ToolResult] = []
    for request in read_requests(turn.message, turn.gate.names, turn.gate, earlier):
        if request.topic == "order":
            said, found = await _draft_orders(turn, list(turn.gate.orders))
        else:
            said, found = await _answer_one(turn, request)
        if request.topic not in _NO_FIGURES:
            figures += found
        turn.say(("\n\n" if turn.text else "") + _with_stocks(said, turn))
    if ends := footer(figures):
        turn.say(f"\n\n{ends}")


async def _answer_one(turn: Turn, request: Request) -> tuple[str, list[ToolResult]]:
    if (words := _WORDS_ONLY.get(request.topic)) is not None:
        return words(request), []
    outcomes = await turn.run_all(
        [Call(uuid.uuid4().hex, name, arguments) for name, arguments in request.calls]
    )
    results: Results = {}
    problems: list[str] = []
    for (name, _), outcome in zip(request.calls, outcomes, strict=True):
        if isinstance(outcome, ToolResult):
            results.setdefault(name, []).append(outcome)
        elif str(outcome) not in problems:
            problems.append(str(outcome))
    if not results:
        return "\n\n".join(problems), []
    said = _TOPICS.get(request.topic, _summaries)(request, results)
    parts = [said, *(f"One step didn't work: {problem}" for problem in problems)]
    found = [result for of_one in results.values() for result in of_one]
    return "\n\n".join(part for part in parts if part), found


def _with_stocks(text: str, turn: Turn) -> str:
    """Examples name stocks that are here, so they work as they stand."""
    first, second = [*list(turn.gate.names)[:2], "SYMBOL", "OTHER"][:2]
    return text.replace("SYMBOL", first).replace("OTHER", second)


def footer(results: Sequence[ToolResult]) -> str:
    """How old the figures are, and whether they are made up."""
    times = [result.as_of for result in results if result.as_of]
    oldest = min(times, key=lambda at: at[:10]) if times else None
    age = f"Figures as of {moment(oldest)}." if oldest else ""
    demo = "This is synthetic demo data, not a real market." if _made_up(results) else ""
    return " ".join(part for part in (age, demo) if part)


def _made_up(results: Sequence[ToolResult]) -> bool:
    return any(result.synthetic for result in results)


async def _draft_orders(turn: Turn, orders: list[OrderRequest]) -> tuple[str, list[ToolResult]]:
    calls = []
    for order in orders[:5]:
        if order.words & {"stop", "sl", "trigger"} or len(order.prices) > 1:
            continue
        arguments: dict[str, Any] = {
            "symbol": order.symbol,
            "side": order.side,
            "quantity": order.quantity,
        }
        if order.prices:
            arguments |= {"order_type": "LIMIT", "price": order.prices[0]}
        calls.append(Call(uuid.uuid4().hex, "draft_paper_order", arguments))
    if not calls:
        return (
            "Use the Trade panel for a stop-loss order. I can draft market and limit orders.",
            [],
        )
    outcomes = await turn.run_all(calls)
    drafted = [outcome for outcome in outcomes if isinstance(outcome, ToolResult)]
    parts = [draft_words(result) for result in drafted]
    parts += [str(outcome) for outcome in outcomes if not isinstance(outcome, ToolResult)]
    if len(calls) < len(orders):
        parts.append("I left out the rest. Use the Trade panel for those.")
    return "\n\n".join(parts), drafted


def draft_words(result: ToolResult) -> str:
    draft = result.data["draft"]
    ticket = draft["ticket"]
    currency = draft.get("currency", RUPEES)
    price = f" at {amount(ticket['price'], currency)} or better" if ticket.get("price") else ""
    return (
        f"I drafted a paper order to {ticket['side'].lower()} {ticket['quantity']} "
        f"{ticket['symbol']}{price}, about {amount(draft['estimated_value'], currency)} plus "
        f"{amount(draft['estimated_charges'], currency)} in charges. It is not placed unless you "
        "confirm it on the card. A confirmed order waits for the next price that can fill it."
    )


def _name(result: ToolResult) -> str:
    return str(result.data["analysis"]["instrument"]).removeprefix("NSE:")


def _now(found: dict[str, Any], symbol: str) -> str:
    move = found.get("change_pct")
    way = ""
    if move is not None:
        size = percent(move, signed=False)
        way = f", {'up' if move > 0 else 'down'} {size}" if round(move, 2) else ", unchanged"
        way += " from the last close"
    return f"**{symbol}** is at {rupees(found['price'])}{way}."


def _signal(technicals: dict[str, Any] | None) -> str:
    if technicals is None:
        return "too little history to score"
    return READING[technicals["signal"]]


def _stock(request: Request, results: Results) -> str:
    """The points for and against, in the order a careful reader wants them."""
    symbol = request.stocks[0]
    parts: list[str] = []
    up: list[str] = []
    against: list[str] = []
    unknown: list[str] = []
    if live := results.get("get_live_analysis"):
        found = live[0].data["analysis"]
        technicals = found["technicals"]
        parts.append(_now(found, symbol))
        if technicals is None:
            unknown.append("There is too little price history to judge the trend.")
        else:
            parts[0] += (
                f" The technical score is {technicals['score']} of 100, "
                f"{_signal(technicals)}, with the trend {technicals['trend'].replace('_', ' ')}."
            )
            up += [spell(reason) for reason in technicals["reasons"]]
            against += [spell(risk) for risk in technicals["risks"]]
            for item in technicals["checklist"]:
                if item["passed"] is None:
                    unknown.append(f"{item['check']}: can't be judged from this data.")
                else:
                    (up if item["passed"] else against).append(check(item["check"], item["passed"]))
    if history := results.get("get_price_history"):
        bars = history[0].data["bars"]
        change = (bars[-1]["close"] / bars[0]["close"] - 1) * 100 if bars[0]["close"] else 0.0
        way = "rose" if change > 0 else "fell"
        words = f"The price {way} {percent(change, signed=False)} since {day(bars[0]['date'])}."
        (up if change > 0 else against).append(words)
    if forecast := results.get("get_stock_forecast"):
        if forecast[0].data["forecasts"]:
            parts.append(_forecast_words(forecast[0]))
        elif forecast[0].data["held_back"]:
            unknown.append(f"What it may do next: {forecast[0].data['why_none']}")
        else:
            unknown.append("What it may do next: no model has saved a forecast for it.")
    if news := results.get("get_stock_news"):
        count = len(news[0].data["news"])
        close = sum(item["level"] == "company" for item in news[0].data["news"])
        if count:
            may = "1 headline may matter" if count == 1 else f"{count} headlines may matter"
            about = f"{close or 'none'} of them about the company itself"
            unknown.append(f"What the news means: {may}, {about}. Read the news on the card.")
    for heading, lines in (
        ("For it", up),
        ("Against it", against),
        ("Not known", unknown),
    ):
        if lines:
            parts.append("\n".join([f"**{heading}**", "", *(f"- {line}" for line in lines)]))
    return "\n\n".join([*parts, NOT_ADVICE])


def _compare(request: Request, results: Results) -> str:
    scored = [r for r in results.get("get_live_analysis", []) if r.data["analysis"]["technicals"]]
    scored.sort(key=lambda r: r.data["analysis"]["technicals"]["score"], reverse=True)
    if not scored:
        return "There is too little price history to compare them."
    lines = [
        f"- {_now(r.data['analysis'], _name(r))} "
        f"Technical score {r.data['analysis']['technicals']['score']} of 100, "
        f"{_signal(r.data['analysis']['technicals'])}."
        for r in scored
    ]
    scores = {r.data["analysis"]["technicals"]["score"] for r in scored}
    first = (
        "They have the same technical score."
        if len(scores) == 1 and len(scored) > 1
        else f"**{_name(scored[0])}** has the higher technical score now."
    )
    return "\n\n".join([first, "\n".join(lines), NOT_ADVICE])


def _price(request: Request, results: Results) -> str:
    parts = []
    if quote := results.get("get_quote"):
        parts.append(_now(quote[0].data, request.stocks[0]))
    if history := results.get("get_price_history"):
        parts.append(tidy(history[0].summary))
    return " ".join(parts)


def _forecast(request: Request, results: Results) -> str:
    symbol = request.stocks[0]
    parts = []
    if found := results.get("get_stock_forecast"):
        parts.append(
            _forecast_words(found[0])
            if found[0].data["forecasts"]
            else tidy(found[0].summary)
            if found[0].data["held_back"]
            else f"No forecast is saved for {symbol}. {found[0].data.get('why_none') or ''} "
            "This app shows a chance only when a model gave one, so I won't guess."
        )
    if live := results.get("get_live_analysis"):
        analysis = live[0].data["analysis"]
        parts.append(
            f"{_now(analysis, symbol)} Its prices give "
            f"{_signal(analysis['technicals'])}. {NOT_ADVICE}"
        )
    return "\n\n".join(parts)


def _forecast_words(result: ToolResult) -> str:
    """Each chance with the state and the record of its model, and without the model's id."""
    symbol, forecasts = result.data["symbol"], result.data["forecasts"]
    # Each horizon has a model of its own. What is the same for all of them is said once, below.
    judged = [f"{_STAGES[one['model_stage']]} {one['track_record']}" for one in forecasts]
    same = len(set(judged)) == 1
    lines = [
        f"- **{_ahead(one['horizon'])}**: {one['probability']:.0%} chance of a gain, and "
        f"{percent(one['net_expected_return'] * 100)} expected after costs."
        + ("" if same else f" {said}")
        for one, said in zip(forecasts, judged, strict=True)
    ]
    until = day(forecasts[0]["as_of"])
    head = f"What the forecast models say about {symbol}, from prices up to {until}:"
    if len(forecasts) == 1:
        head = f"What the forecast model says about {symbol}, from prices up to {until}:"
    last = []
    if same:
        several = "This holds for each of these models. " if len(forecasts) > 1 else ""
        last = ["", several + judged[0]]
    return "\n".join([head, "", *lines, *last])


def _ahead(sessions: int) -> str:
    return "Next session" if sessions == 1 else f"Next {sessions} sessions"


def _rankings(request: Request, results: Results) -> str:
    found = results["get_forecast_rankings"][0].data
    model, ahead = found["model"], _ahead(found["horizon"]).lower()
    if model is None:
        return f"No forecast is saved for the {ahead}. {found['why_none']}"
    if found["held_back"]:
        return (
            f"I rank no stock for the {ahead}, because the model has not been approved for use. "
            "The AI view can show its ranking anyway, under Rankings."
        )
    picked = found["bullish"] + found["bearish"]
    if not picked:
        head = (
            f"No stock passed the model's limits for the {ahead}, of {found['considered']} "
            "checked. That is a normal answer: I name none rather than a weak one."
        )
        return f"{head} {_STAGES[model['stage']]}"

    def line(title: str, stocks: list[dict[str, Any]]) -> str:
        names = [
            f"**{one['forecast']['symbol']}** ({one['forecast']['probability']:.0%} chance of a "
            "gain)"
            for one in stocks
        ]
        return f"- {title}: {', '.join(names) or 'none passed the limits'}"

    record = found["forecasts"][0]["track_record"]
    lines = [
        line("Expected to rise", found["bullish"]),
        line("Expected to fall", found["bearish"]),
    ]
    head = f"The {ahead}, of {found['considered']} stocks checked:"
    return "\n".join([head, "", *lines, "", f"{_STAGES[model['stage']]} {record}"])


def _stock_news(request: Request, results: Results) -> str:
    symbol = request.stocks[0]
    counts = [
        _count(len(found[0].data[key]), what) + rest
        for name, key, what, rest in (
            ("get_stock_news", "news", "headline", " that may matter"),
            ("get_company_announcements", "announcements", "company announcement", ""),
            ("get_event_impacts", "events", "headline", " that a rule links to it"),
        )
        if (found := results.get(name))
    ]
    listed = ", ".join(counts)
    return (
        f"I found this for {symbol}: {listed}. Other people wrote these texts, so I list them as "
        "they are and don't judge them."
    )


def _news(request: Request, results: Results) -> str:
    return (
        f"{tidy(results['get_event_impacts'][0].summary)} The card lists each headline, the "
        "stocks it could touch, and why."
    )


def _market(request: Request, results: Results) -> str:
    parts = []
    if overview := results.get("get_market_overview"):
        breadth = overview[0].data["breadth"]
        rose, fell = breadth["advances"], breadth["declines"]
        mood = "More stocks rose than fell" if rose > fell else "More stocks fell than rose"
        if rose == fell:
            mood = "As many stocks rose as fell"
        sectors = overview[0].data["sectors"]
        text = f"{mood}: **{rose} up, {fell} down**."
        if len(sectors) > 1:
            best, worst = sectors[0], sectors[-1]
            text += (
                f" {best['sector']} did best ({percent(best['change_pct'])}) and "
                f"{worst['sector']} worst ({percent(worst['change_pct'])})."
            )
        parts.append(text)
    if regime := results.get("get_market_regime"):
        parts.append(tidy(regime[0].summary))
    return "\n\n".join(parts)


def _scan(request: Request, results: Results) -> str:
    result = results["scan_live_analysis"][0]
    rows = result.data["rows"]
    if not rows:
        return (
            "No stock is being followed live now, so I can rank nothing. Ask about one stock, "
            "or open the Screener."
        )
    asked = next(arguments for name, arguments in request.calls if name == "scan_live_analysis")
    weak = asked["order"] == "lowest"
    shown = len(rows) if request.topic == "ideas" else 3
    top = ", ".join(f"{r['instrument'].removeprefix('NSE:')} ({r['score']})" for r in rows[:shown])
    kind = "weakest" if weak else "strongest"
    return f"The {kind} technical scores now: **{top}**. The card has the rest. {NOT_ADVICE}"


def _ideas(request: Request, results: Results) -> str:
    """What the model ranks and what the past prices say, because either may have nothing."""
    parts = [
        words(request, {name: results[name]})
        for name, words in (("get_forecast_rankings", _rankings), ("scan_live_analysis", _scan))
        if name in results
    ]
    return "\n\n".join(["I don't pick stocks for you. This is what the data shows.", *parts])


def _leads(request: Request, results: Results) -> str:
    result = results["get_daily_leads"][0]
    leads = result.data["leads"]
    if not leads:
        return tidy(result.summary)
    listed = {lead["symbol"] for lead in leads}
    asked = [symbol.removeprefix("NSE:") for symbol in request.stocks]
    parts = [f"{symbol} is not on this list." for symbol in asked if symbol not in listed]
    count = len(leads)
    parts.insert(0, f"The list of {day(result.data['day'])} has {_count(count, 'lead')}.")
    if older := result.data["unlisted_day"]:
        parts[0] += f" It is an older one: none is saved for {day(older)} yet."
    lines = [
        f"- **{lead['symbol']}**, close {rupees(lead['close'])}. For: "
        f"{' '.join(map(spell, lead['reasons'][:2]))} Against: {spell(lead['against'][0])} "
        f"Wrong if it falls under {rupees(lead['invalid_below'])}."
        for lead in leads
        if not asked or lead["symbol"] in asked
    ]
    if lines:
        parts.append("\n".join(lines))
    return "\n\n".join(
        [*parts, "Fixed rules picked them. A lead is a stock worth a look, not an order or advice."]
    )


def _sector(request: Request, results: Results) -> str:
    """The strongest move first, as the card has them."""
    result = results["list_instruments"][0]
    moved = [row for row in result.data["instruments"] if row["change_pct"] is not None]
    if not moved:
        return tidy(result.summary)
    moved.sort(key=lambda row: row["change_pct"], reverse=True)
    best, worst = moved[0], moved[-1]
    text = tidy(result.summary)
    if len(moved) > 1:
        text += (
            f" In the last session **{best['symbol']}** did best ({percent(best['change_pct'])}) "
            f"and **{worst['symbol']}** worst ({percent(worst['change_pct'])})."
        )
    return f"{text} {NOT_ADVICE}"


def _portfolio(request: Request, results: Results) -> str:
    if not (found := results.get("get_paper_account")):
        return _summaries(request, results)
    account = found[0].data
    profit = float(account["equity"]) - float(account["starting_cash"])
    change = (
        "unchanged since the start"
        if round(profit, 2) == 0
        else f"{rupees(profit, signed=True)} since the start"
    )
    held, waiting = len(account["positions"]), _open_orders(account)
    text = (
        f"Your paper account is worth **{rupees(account['equity'])}**, {change}, with "
        f"{rupees(account['cash'])} in cash. "
    )
    if (total := account.get("total")) is not None:  # it has dollars too
        cash = " and ".join(amount(b["cash"], b["currency"]) for b in account["balances"])
        text = (
            f"Your paper account is worth **{rupees(total['equity'])}** in all, with {cash} in "
            f"cash. A dollar counts as {rupees(total['rates'][0]['rate'])}. "
        )
    text += f"You hold {_count(held, 'stock')} and have {_count(len(waiting), 'order')} waiting."
    if account["trading_state"] != "ACTIVE":
        stopped = account["trading_state"] == "HALTED"
        text += " Trading is stopped now." if stopped else " Only sells are allowed now."
    return text


def _open_orders(account: dict[str, Any]) -> list[dict[str, Any]]:
    return [order for order in account["orders"] if order["status"] in ("OPEN", "PARTIAL")]


def _count(count: int, thing: str) -> str:
    return f"{count or 'no'} {thing}{'' if count == 1 else 's'}"


def _cancel(request: Request, results: Results) -> str:
    waiting = _open_orders(results["get_paper_account"][0].data)
    if not waiting:
        return "You have no order waiting, so there is nothing to cancel."
    lines = [
        f"- {order['side'].capitalize()} {order['quantity']} {order['symbol']}: "
        f"type `/cancel {order['id']}`"
        for order in waiting[:10]
    ]
    return "\n".join(
        ["Press Cancel beside the order under **Orders**, or name it here:", "", *lines]
    )


def _backtest(request: Request, results: Results) -> str:
    runs = results["run_backtest"]
    lines = [f"- {tidy(run.summary)}" for run in runs]
    spec = runs[0].data["spec"]
    if len(request.stocks) == 1:
        setup = (
            "These rules choose between stocks. With one stock there is nothing to choose between, "
            f"so this shows what holding {request.stocks[0]} returned after charges, and it is no "
            "test of the rule. Name more stocks, or none for all of them."
        )
    else:
        among = f" of {', '.join(request.stocks)}" if request.stocks else " of all stocks here"
        best = "stock" if spec["top_n"] == 1 else str(spec["top_n"])
        setup = (
            "The Backtests panel runs the full test: it sends each order through the risk limits "
            "of the paper account, which refuse orders and can stop trading, so **its return "
            f"differs from this one**. Settings: the top {best}{among} by the last "
            f"{spec['lookback']} sessions, changed every {spec['rebalance_days']} sessions, after "
            "Indian charges."
        )
    setup += " Past results say nothing sure about the future."
    return "\n\n".join(["\n".join(lines) if len(lines) > 1 else lines[0][2:], setup])


def _research(request: Request, results: Results) -> str:
    started = [str(arguments["symbol"]) for _, arguments in request.calls][
        : len(results["start_research"])
    ]
    rest = f" I start three at a time, so I left out {request.text}." if request.text else ""
    return (
        f"Research on {' and '.join(started)} has started. The card shows its progress, and the "
        f"report when it is done. You can go on asking in the meantime.{rest}"
    )


def _research_runs(request: Request, results: Results) -> str:
    count = len(results["list_research_runs"][0].data["runs"])
    return f"You have {_count(count, 'research run')}." + (" Open one to read it." if count else "")


def _alerts(request: Request, results: Results) -> str:
    count = len(results["list_alerts"][0].data["alerts"])
    hint = ' To add one, write for example "alert me when SYMBOL goes above 120".'
    return f"There {'is' if count == 1 else 'are'} {_count(count, 'alert')}.{'' if count else hint}"


def _proposal(request: Request, results: Results) -> str:
    kind = next(iter(results.values()))[0].data["proposal"]["kind"]
    if kind == "alert":
        return "Nothing is set yet. The card shows the alert, and only your press there sets it."
    if kind == "memory":
        return (
            "Nothing is saved until you press the button on the card. Only an AI model uses saved "
            "facts, and none is connected now, so my fixed rules answer as before."
        )
    return "Nothing is changed until you press the button on the card."


def _services(request: Request, results: Results) -> str:
    services = results["get_service_status"][0].data["services"]
    lines = [f"- **{s['title']}**: {tidy(s['detail'])}" for s in services]
    return "\n".join(["This is connected:", "", *lines])


def _summaries(request: Request, results: Results) -> str:
    return " ".join(tidy(result.summary) for found in results.values() for result in found)


def _unclear_order(request: Request) -> str:
    symbol = request.stocks[0] if request.stocks else "SYMBOL"
    return (
        "I drafted nothing, because I couldn't read the order for sure. Name the stock and the "
        f'number of shares, for example "buy 10 {symbol}" or "buy 10 {symbol} at 120".'
    )


def _unclear_alert(request: Request) -> str:
    symbol = request.stocks[0] if request.stocks else "SYMBOL"
    return (
        "Name one stock and a price or a move, for example "
        f'"alert me when {symbol} goes above 120" or "alert me when {symbol} falls 3%".'
    )


def _unclear_research(request: Request) -> str:
    symbol = request.stocks[0] if request.stocks else "SYMBOL"
    return (
        "I started no research, because it needs a plain request that names the stock. For that, "
        f'write "research {symbol}".'
    )


def _short(text: str) -> str:
    text = " ".join(text.split()).rstrip(" .")
    return text if len(text) <= 200 else f"{text[:200]}…"


_WORDS_ONLY: dict[str, Callable[[Request], str]] = {
    "meaning": lambda request: meaning(request.text) or "",
    "thanks": lambda _: "You're welcome. Ask about a stock, the market or your account any time.",
    "stop": lambda _: (
        "I can't stop or start trading from the chat. Press **Stop trading** at the top of the "
        "window: it takes one press and refuses every new order until someone allows them again."
    ),
    "sell_all": lambda _: (
        "I drafted nothing. I draft one order at a time, so that you can check each one. Name the "
        'stock and the number of shares, for example "sell 10 SYMBOL". Your holdings are under '
        "Positions."
    ),
    "limits": lambda _: (
        "Your risk limits, and how much of each is used, are under **Positions**, then **Limits**. "
        "Every order is checked against them, also one that I draft. An admin can change them."
    ),
    "help": lambda _: f"{NO_MODEL}\n\n{CAN_ASK}",
    "model": lambda _: f"I am the assistant of this app, not a person. {NO_MODEL}",
    "unknown": lambda _: f"I can't answer that one. {NO_MODEL}\n\n{CAN_ASK}",
    "unknown_stock": lambda request: (
        f"I have no prices for {request.stocks[0]}, so I can't say anything about it. "
        "Search for a stock with Ctrl K to see which ones are here."
    ),
    "not_understood": lambda request: (
        f'I could not place this part, so I left it out: "{_short(request.text)}".'
    ),
    "too_many": lambda request: (
        f'That is a lot for one message, so I left this out: "{_short(request.text)}". Ask for it '
        "in the next one."
    ),
    "research_unclear": _unclear_research,
    "order_unclear": _unclear_order,
    "alert_unclear": _unclear_alert,
    "watchlist_unclear": lambda _: (
        'Name the stock, for example "add SYMBOL to my watchlist" or '
        '"remove SYMBOL from my watchlist".'
    ),
}

_TOPICS: dict[str, Callable[[Request, Results], str]] = {
    "stock": _stock,
    "compare": _compare,
    "price": _price,
    "forecast": _forecast,
    "rankings": _rankings,
    "stock_news": _stock_news,
    "news": _news,
    "market": _market,
    "scan": _scan,
    "ideas": _ideas,
    "leads": _leads,
    "sector": _sector,
    "portfolio": _portfolio,
    "cancel": _cancel,
    "backtest": _backtest,
    "research": _research,
    "research_plan": lambda request, results: (
        f"Here is the plan for {request.stocks[0]}. Nothing has started: tick the researchers "
        "on the card and press Start."
    ),
    "research_runs": _research_runs,
    "schedule": lambda request, results: (
        "Nothing is saved yet. The card shows the schedule, and only your press there saves it."
    ),
    "alert": _proposal,
    "watchlist": _proposal,
    "memory": _proposal,
    "alerts": _alerts,
    "services": _services,
}
