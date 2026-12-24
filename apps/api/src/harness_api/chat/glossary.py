"""Plain meanings of the terms this app shows, for "what is RSI?" with no language model."""

from __future__ import annotations

import re

_ASKED = re.compile(
    r"\b(?:what(?:'s| is| are| does)|explain|define|meaning of|how (?:do i|to) read)\b"
)

# The words that name the term, then what it means here.
_TERMS: tuple[tuple[str, str], ...] = (
    (
        r"rsi",
        "**RSI** compares the size of recent rises and falls, from 0 to 100. Above 70 is often "
        "called overbought (it rose fast), and below 30 oversold (it fell fast).",
    ),
    (
        r"macd",
        "**MACD** is the distance between a fast and a slow average of the price. When it turns "
        "down, the rise is losing speed. When it turns up, the fall is.",
    ),
    (
        r"vwap",
        "**VWAP** is the average price of the day, in which larger trades count more. A price "
        "above it means buyers paid more than the average so far today.",
    ),
    (
        r"(?:ma|sma)\s?\d*|moving averages?",
        "A **moving average** is the average close of the last sessions: 5 for MA5, 20 for SMA 20. "
        "A price above it is higher than it was on average in that time.",
    ),
    (
        r"support|resistance",
        "**Support** is a level where falls stopped before, and **resistance** one where rises "
        "stopped before. Both describe the past, and a price can go through either.",
    ),
    (
        r"volatility",
        "**Volatility** is how much a price moves on a usual day, up or down. A higher number "
        "means larger swings, not a direction.",
    ),
    (
        r"drawdown|deepest fall|worst fall",
        "**Drawdown** is the fall from a high point to the lowest point after it. The deepest one "
        "says how bad holding it felt at its worst.",
    ),
    (
        r"sharpe(?: ratio)?",
        "The **Sharpe ratio** is the return divided by its ups and downs. Below 0 it lost money, "
        "and above 1 is usually called good. A short test can show a high one by luck.",
    ),
    (
        r"backtest(?:ing)?s?",
        "A **backtest** runs a trading rule over past prices, with costs, to see what it would "
        "have earned. A good past result doesn't promise a future one.",
    ),
    (
        r"stop[- ]loss(?: order)?|sl(?:-m)?(?: order)?",
        "A **stop-loss order** waits until the price reaches a trigger, and then sells to limit a "
        "loss. SL then uses your limit price, and SL-M sells at the market price.",
    ),
    (
        r"limit order",
        "A **limit order** buys or sells only at your price or a better one. It may never fill.",
    ),
    (
        r"market order",
        "A **market order** takes the price there is. In this paper account it fills at the next "
        "session's close.",
    ),
    (
        r"paper (?:trading|money|account)",
        "**Paper trading** uses made-up money. Orders here never reach a broker.",
    ),
    (
        r"technical score|score",
        "The **technical score** goes from 0 to 100. Fixed rules give points for trend, averages, "
        "volume, MACD and RSI of past prices. It is not a forecast or advice.",
    ),
)


def meaning(text: str) -> str | None:
    """What the asked term means. ``text`` is in small letters."""
    if not _ASKED.search(text):
        return None
    return next((said for words, said in _TERMS if re.search(rf"\b(?:{words})\b", text)), None)
