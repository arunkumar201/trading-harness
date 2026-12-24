"""Reads a plain question without a language model and picks the tools that answer it.

These are fixed rules over what the person typed. They only choose what to look up, or what to put
on a card for the person to confirm. An order still needs the gate's own, stricter reading, and so
does research. What the rules can't place gets an honest answer, never a guess.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from harness.sectors import asked_sector

from harness_api.chat.gate import TurnGate
from harness_api.chat.glossary import meaning
from harness_api.chat.proposals import ASKED_FOR

Topic = Literal[
    "stock",
    "compare",
    "price",
    "forecast",
    "stock_news",
    "market",
    "scan",
    "sector",
    "news",
    "portfolio",
    "backtest",
    "research",
    "research_plan",
    "schedule",
    "research_runs",
    "order",
    "order_unclear",
    "cancel",
    "alert",
    "alert_unclear",
    "alerts",
    "watchlist",
    "watchlist_unclear",
    "services",
    "model",
    "help",
    "meaning",
    "limits",
    "rankings",
    "stop",
    "sell_all",
    "thanks",
    "unknown",
    "unknown_stock",
]

_MOST_STOCKS = 4
# Tickers that are also everyday words. Typed in small letters they count as the word.
_WORDS = frozenset("idea sail angel force global orient action safari trident sun coal".split())  # noqa: SIM905
_TOKEN = re.compile(r"(?:(?:NSE|BSE):)?[A-Za-z0-9&-]+", re.IGNORECASE)
_NOT_STOCKS = frozenset("NIFTY SENSEX BANKNIFTY EBITDA MACD VWAP SEBI".split())  # noqa: SIM905
_NOISE = re.compile(r"\(demo\)|\b(?:ltd|limited)\b\.?", re.IGNORECASE)
_TICKER = re.compile(r"\b(?:(?:NSE|BSE):)?[A-Z][A-Z0-9&-]{3,19}\b")
_SAME_STOCK = re.compile(r"\b(it|its|this stock|that stock|the stock|same stock)\b", re.IGNORECASE)
# "Which stocks could it touch" asks about all of them, whatever the chat was about before.
_NO_SINGLE_STOCK = re.compile(
    r"\b(?:which|what) (?:stocks?|shares?|companies)\b|\bthe (?:market|news)\b"
)
_LEVEL = r"(?:₹|rs\.?|inr)?\s*(\d[\d,]*(?:\.\d+)?)\s*(%|per ?cent)?"
_ABOVE = re.compile(
    r"\b(?:above|over|crosses|reaches|hits|exceeds|(?:rises|goes|up|gains)(?: (?:to|by|above))?)\s*"
    + _LEVEL
)
_BELOW = re.compile(
    r"\b(?:below|under|(?:drops|falls|goes down|down|slips|loses)(?: (?:to|by|below))?)\s*" + _LEVEL
)
_MOVES = re.compile(r"\bmoves?(?: (?:by|more than|over))*\s*" + _LEVEL)

_STRATEGIES = {
    "momentum": re.compile(r"\bmomentum\b"),
    "mean_reversion": re.compile(r"\bmean[-_ ]?reversion\b|\breversal\b"),
    "equal_weight": re.compile(r"\bequal[-_ ]?weight(?:ed)?\b"),
}


def _any(*words: str) -> re.Pattern[str]:
    return re.compile(rf"\b(?:{'|'.join(words)})\b")


_HELP = _any("help", "what can you do", "how do you work", "what can i ask", "commands")
_MODEL = _any(
    "which model",
    "what model",
    "are you (?:an? )?(?:ai|bot|human|person|gpt|gemini)",
    "who are you",
)
_SERVICES = _any("connected", "services", "data sources?", "is everything (?:ok|working|up)")
_BACKTEST = _any("back-?test(?:s|ed|ing)?", "test (?:a|the|my)? ?strateg(?:y|ies)")
_PORTFOLIO = _any(
    "portfolio", "holdings?", "positions?", "my account", "paper account", "my cash", "my profit",
    "my loss(?:es)?", "p&l", "pnl", "my orders?", "my limits?", "my performance", "how am i doing",
)  # fmt: skip
_FORECAST = _any(
    "forecasts?", "predict(?:ion|ions|s|ed)?", "chances?", "probabilit(?:y|ies)", "likely", "odds",
    "next (?:week|month|few days)", "outlook",
)  # fmt: skip
# A question about what comes, for all stocks. "Which stocks look strongest" reads past prices.
_EXPECTED = _any(
    _FORECAST.pattern, "tomorrow", "expect(?:s|ed)?", "rankings?",
    "(?:will|going to|might|could) (?:rise|fall|go)",
)  # fmt: skip
_NEWS = _any(
    "news", "headlines?", "events?", "announce(?:d|ments?)?", "filings?", "impacts?", "happened to"
)
_PRICE = _any(
    "price", "prices", "quote", "trading at", "how much is", "chart", "history", "ltp", "close"
)
_WEAK = _any("weak(?:est)?", "worst", "bearish", "lowest", "falling", "sells?", "avoid")
_SCAN = _any(
    "strong(?:est)?", "best", "bullish", "highest", "scan", "screen", "top (?:\\d+ )?stocks",
    "rank(?:ed|ing)?", "ideas?", "opportunit(?:y|ies)", "weak(?:est)?", "worst", "bearish",
    "which stocks?", "what (?:stocks?|should i buy)",
)  # fmt: skip
_MARKET = _any(
    "market", "markets", "sectors?", "nifty", "sensex", "index", "gainers?", "losers?", "movers?",
    "breadth", "regime", "today", "volatil(?:e|ity)",
)  # fmt: skip
_SECTORS = _any("sectors?", "gainers?", "losers?", "movers?", "breadth")
_LIMITS = _any("(?:risk|order|loss|trading|my) limits?")
_STOP = _any("(?:stop|halt|pause|resume|restart) (?:all )?trading", "kill switch")
_SELL_ALL = _any("sell (?:all|everything)", "close (?:all|everything|my positions?)")
_THANKS = re.compile(
    r"(?:thanks?|thank you|thx|ok(?:ay)?|great|cool|nice)(?: (?:you|a lot|so much))?[.!]*"
)
_RUNS = _any("research (?:runs?|reports?)", "my research", "reports?")
_PLAN = _any("plan (?:the |a |some )?research", "research plan")
_ORDER = re.compile(r"\b(?:buy|sell|purchase|order)\b")
_ASKS = re.compile(r"\b(?:should|would|could i|is it|worth|why|when|good time|or)\b|\?")
_ADD = _any("add", "put", "include", "watch", "track", "follow")
_REMOVE = _any("remove", "delete", "drop", "take off", "stop watching", "unwatch")


_WORDS_ALONE: tuple[tuple[Topic, re.Pattern[str]], ...] = (
    ("stop", _STOP),
    ("sell_all", _SELL_ALL),
    ("limits", _LIMITS),
)


@dataclass(frozen=True, slots=True)
class Request:
    """What to look up, side by side, and what the answer is about."""

    topic: Topic
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    stocks: list[str] = field(default_factory=list)
    text: str = ""
    """What was typed, where the answer needs it."""


def find_stocks(text: str, names: Mapping[str, str]) -> list[str]:
    """The stocks a text names, by symbol or by company name, in the order they appear."""
    found: dict[str, int] = {}
    # The app writes a BSE listing as "INFY BSE".
    text = re.sub(
        r"\b([A-Za-z0-9&-]+) BSE\b",
        lambda m: f"BSE:{m[1]}" if f"BSE:{m[1].upper()}" in names else m[0],
        text,
    )
    for word in _TOKEN.finditer(text):
        symbol = word[0].upper().removeprefix("NSE:")
        typed_small = word[0] != word[0].upper()
        plain_word = typed_small and (len(symbol) < 4 or word[0].lower() in _WORDS)
        if symbol in names and not plain_word:
            found.setdefault(symbol, word.start())
    lowered = f" {' '.join(re.findall(r'[a-z0-9&]+', text.lower()))} "
    for symbol, name in names.items():
        if symbol.startswith("BSE:"):  # a company's name alone means its NSE listing
            continue
        plain = " ".join(re.findall(r"[a-z0-9&]+", _NOISE.sub(" ", name).lower()))
        if len(plain) > 3 and symbol not in found and (at := lowered.find(f" {plain} ")) >= 0:
            found[symbol] = at
    return sorted(found, key=lambda symbol: found[symbol])


def read_request(
    message: str, names: Mapping[str, str], gate: TurnGate, earlier: Sequence[str] = ()
) -> Request:
    """``earlier`` is the chat before, oldest first, for "what about its news?"."""
    text = " ".join(message.lower().replace("\u2019", "'").split())
    stocks = find_stocks(message, names)
    sector = asked_sector(text)
    # In "show me it stocks", it is the sector.
    if not (stocks or sector) and _SAME_STOCK.search(text) and not _NO_SINGLE_STOCK.search(text):
        stocks = next((s for t in reversed(earlier) if (s := find_stocks(t, names))), [])[:1]

    if not gate.orders and not stocks:
        for topic, words in _WORDS_ALONE:
            if words.search(text):
                return Request(topic)
        if _THANKS.fullmatch(text):
            return Request("thanks")
        if meaning(text):
            return Request("meaning", text=text)
    if (change := _change(text, stocks, gate)) is not None:
        return change
    if stocks and _PLAN.search(text):
        return Request("research_plan", [("plan_research", {"symbol": stocks[0]})], stocks)
    if gate.research:
        return Request(
            "research",
            [("start_research", {"symbol": symbol}) for symbol in sorted(gate.research)[:3]],
        )
    if _BACKTEST.search(text):
        asked = [name for name, words in _STRATEGIES.items() if words.search(text)]
        return Request(
            "backtest", [("run_backtest", {"strategy": name}) for name in asked or ["momentum"]]
        )
    if stocks:
        return _about_stocks(text, stocks[:_MOST_STOCKS])
    return _about_everything(message, text, names)


def _change(text: str, stocks: list[str], gate: TurnGate) -> Request | None:
    """What the person wants changed. It becomes a card to confirm, or a hint how to ask."""
    if gate.orders:
        return Request("order")
    if re.search(r"\bcancel\b.*\borders?\b|\bcancel (?:it|that|all)\b", text):
        return Request("cancel", [("get_paper_account", {})])
    # "Alert me each day when X is above 100" is an alert: it has a price or a move.
    if ASKED_FOR["propose_schedule"].search(text) and _condition(text) is None:
        return Request("schedule", [("propose_schedule", _schedule(text))])
    if ASKED_FOR["propose_alert"].search(text):
        if not stocks and not re.search(r"\d", text):
            return Request("alerts", [("list_alerts", {"limit": 50})])
        condition = _condition(text)
        if len(stocks) != 1 or condition is None:
            return Request("alert_unclear", stocks=stocks)
        return Request("alert", [("propose_alert", {"symbol": stocks[0], **condition})], stocks)
    if ASKED_FOR["propose_watchlist_change"].search(text):
        action = "remove" if _REMOVE.search(text) else "add" if _ADD.search(text) else None
        if not stocks or action is None:
            return Request("watchlist_unclear")
        call = ("propose_watchlist_change", {"action": action, "symbols": stocks[:20]})
        return Request("watchlist", [call], stocks)
    if _ORDER.search(text) and re.search(r"\d", text) and not _ASKS.search(text):
        return Request("order_unclear", stocks=stocks)
    return None


_CLOCK = re.compile(r"\b(?:(\d{1,2})(?::([0-5]\d))?\s*(am|pm)|([01]?\d|2[0-3]):([0-5]\d))\b")
_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _schedule(text: str) -> dict[str, Any]:
    """The time and the days that the words name. The card shows them before anything is saved."""
    at = "08:30" if "morning" in text else "18:00"
    if found := _CLOCK.search(text):
        if found[3]:
            hour = int(found[1]) % 12 + (12 if found[3] == "pm" else 0)
            minute = found[2] or "00"
        else:
            hour, minute = int(found[4]), found[5]
        if hour < 24:
            at = f"{hour:02}:{minute}"
    days = [n for n, name in enumerate(_DAYS) if name in text]
    if "weekday" in text:
        days = [0, 1, 2, 3, 4]
    return {"text": text[:1000], "at": at, "weekdays": days}


def _condition(text: str) -> dict[str, Any] | None:
    for pattern, price, move in (
        (_BELOW, "price_below", "move_down"),
        (_ABOVE, "price_above", "move_up"),
        (_MOVES, None, "move_any"),
    ):
        if found := pattern.search(text):
            level = found[1].replace(",", "")
            if found[2]:
                return {"condition": move, "level": level}
            if price:
                return {"condition": price, "level": level}
    return None


def _about_stocks(text: str, stocks: list[str]) -> Request:
    each = [{"symbol": symbol} for symbol in stocks]
    if len(stocks) > 1:
        return Request("compare", [("get_live_analysis", one) for one in each], stocks)
    one = each[0]
    if _FORECAST.search(text):
        return Request(
            "forecast", [("get_stock_forecast", one), ("get_live_analysis", one)], stocks
        )
    if _NEWS.search(text):
        news = ("get_stock_news", "get_company_announcements", "get_event_impacts")
        return Request("stock_news", [(name, one) for name in news], stocks)
    if _PRICE.search(text):
        return Request("price", [("get_quote", one), ("get_price_history", one)], stocks)
    whole = ("get_live_analysis", "get_price_history", "get_stock_forecast", "get_stock_news")
    return Request("stock", [(name, one) for name in whole], stocks)


def _sessions_ahead(text: str) -> int:
    """The horizon that the words mean, of those the models have. A week when they name none."""
    if re.search(r"\btomorrow\b|\bnext (?:day|session)\b|\b(?:1|one) (?:day|session)\b", text):
        return 1
    if re.search(r"\b(?:2|two) weeks\b|\bfortnight\b|\b(?:10|ten) (?:days|sessions)\b", text):
        return 10
    if re.search(r"\bmonth\b|\b(?:4|four) weeks\b|\b(?:20|twenty) (?:days|sessions)\b", text):
        return 20
    return 5


def _about_everything(message: str, text: str, names: Mapping[str, str]) -> Request:
    if _HELP.search(text) or text in ("hi", "hello", "hey"):
        return Request("help")
    if _MODEL.search(text):
        return Request("model")
    if _RUNS.search(text):
        return Request("research_runs", [("list_research_runs", {"limit": 10})])
    if _PORTFOLIO.search(text):
        return Request("portfolio", [("get_paper_account", {}), ("get_paper_performance", {})])
    sector = asked_sector(text)
    missing = [t for t in _TICKER.findall(message) if t not in names and t not in _NOT_STOCKS]
    if missing and not sector:  # FMCG is a sector, not a stock
        return Request("unknown_stock", stocks=missing[:1])
    if _NEWS.search(text):
        return Request("news", [("get_event_impacts", {"limit": 10})])
    if sector:
        return Request("sector", [("list_instruments", {"sector": sector, "limit": 50})])
    if _EXPECTED.search(text) and not _SECTORS.search(text):
        return Request("rankings", [("get_forecast_rankings", {"horizon": _sessions_ahead(text)})])
    if _SCAN.search(text) and not _SECTORS.search(text):
        order = "lowest" if _WEAK.search(text) else "highest"
        return Request("scan", [("scan_live_analysis", {"order": order, "limit": 10})])
    if _MARKET.search(text):
        return Request("market", [("get_market_overview", {}), ("get_market_regime", {})])
    if _SERVICES.search(text):
        return Request("services", [("get_service_status", {})])
    return Request("unknown")
