"""Turns the words of a tool into words for a person: Indian grouping, plain dates, no ids."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from harness.calendar import IST
from harness.domain import RUPEES
from harness.money import amount_text
from harness_analysis.score import SIGNAL_WORDS, Signal

_INSTANT = re.compile(r"\b\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)")
_DAY = re.compile(r"\b\d{4}-\d\d-\d\d\b")
_RUPEES = re.compile(r"(-?)₹(\d[\d,]*(?:\.\d+)?)")
# "as ID." loses the id and keeps the full stop. "Run id ID." goes as a whole.
_ID = re.compile(r"\s+as [0-9a-f]{32}\b|\s*\b(?:Run id )?[0-9a-f]{32}\b\.?")


_AVERAGE = re.compile(r"\bMA(\d+)\b")

# What a check says when it failed. The service only names the check that passes.
_FAILED = {
    "Trend is up": "The trend is not clearly up.",
    "Not stretched above MA5": "The price is stretched far above the 5-session average.",
    "MACD is not turning down": "MACD is turning down.",
    "RSI is not overbought": "RSI is overbought.",
    "Volume shows no selling pressure": "Volume shows selling pressure.",
    "Price is above VWAP": "The price is below VWAP, the average price of the day.",
}

_SCORE = re.compile(r"Score (\d+)/100: ((?:strong )?(?:up|down) reading|no clear reading)\b")

# The service calls these buy and sell. They read past prices, so they must not sound like advice.
READING: dict[Signal, str] = {
    "strong_buy": "a strong up reading",
    "buy": "an up reading",
    "wait": "no clear reading",
    "sell": "a down reading",
    "strong_sell": "a strong down reading",
}

_WITH_ARTICLE = {SIGNAL_WORDS[signal]: words for signal, words in READING.items()}


def day(value: str | date) -> str:
    """18 Dec 2026."""
    found = date.fromisoformat(value) if isinstance(value, str) else value
    return f"{found.day} {found:%b %Y}"


def moment(value: str) -> str:
    """18 Dec 2026, 15:30 IST. A day without a time stays a day."""
    if _DAY.fullmatch(value):
        return day(value)
    at = datetime.fromisoformat(value).astimezone(IST)
    # A source that only knows the day gives midnight.
    return day(at.date()) if at.hour == at.minute == 0 else f"{day(at.date())}, {at:%H:%M} IST"


def rupees(value: Any, *, signed: bool = False) -> str:
    """₹10,00,000.00, with the last three digits together and pairs before them."""
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return "unknown"
    whole, _, paise = f"{abs(amount):.2f}".partition(".")
    head, tail = whole[:-3], whole[-3:]
    pairs = [head[max(end - 2, 0) : end] for end in range(len(head), 0, -2)][::-1]
    shown = f"₹{','.join([*pairs, tail])}.{paise}"
    if amount == 0:
        return shown
    return f"{'-' if amount < 0 else '+' if signed else ''}{shown}"


def amount(value: Any, currency: str) -> str:
    """₹10,00,000.00, or $10,000.00 for dollars."""
    if currency == RUPEES:
        return rupees(value)
    return amount_text(Decimal(str(value)), currency)


def percent(value: float | None, *, signed: bool = True) -> str:
    """``value`` is in percent already."""
    if value is None:
        return "unknown"
    return f"{value:+.2f}%" if signed and round(value, 2) else f"{abs(value):.2f}%"


def spell(text: str) -> str:
    """MA5 is the 5-session average."""
    return _AVERAGE.sub(r"the \1-session average", text)


def check(name: str, passed: bool) -> str:
    """One line of the checklist as a sentence."""
    return spell(f"{name}.") if passed else _FAILED.get(name, f"{name}: no.")


def tidy(text: str) -> str:
    """The same sentence with dates, rupees, signals and ids as a person writes them."""
    text = _INSTANT.sub(lambda found: _or_same(moment, found[0]), text)
    text = _DAY.sub(lambda found: _or_same(day, found[0]), text)
    text = _RUPEES.sub(lambda f: f"{f[1]}{rupees(f[2].replace(',', ''))}", text)
    text = _SCORE.sub(lambda f: f"Technical score {f[1]} of 100, {_WITH_ARTICLE[f[2]]}", text)
    return _ID.sub("", text).strip()


def _or_same(change: Any, text: str) -> str:
    try:
        return str(change(text))
    except ValueError:
        return text
