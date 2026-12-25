"""Splits and bonuses as companies told NSE, from the list on its website.

The address and the words of its ``subject`` are NSE's and may change without notice. Nobody has
checked its terms of use here yet, and this has not run against the real site: do both before you
rely on it. What can't be read is counted and left out, never guessed.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import httpx
from harness.market import ShareAction

_PAGE = "https://www.nseindia.com/companies-listing/corporate-filings-actions"
_LIST = "https://www.nseindia.com/api/corporates-corporateActions"
_RUPEES = r"(?:rs\.?|re\.?|inr|₹)\s*(\d+(?:\.\d+)?)"
_SPLIT = re.compile(rf"\bfrom\s+{_RUPEES}.*?\bto\s+{_RUPEES}", re.IGNORECASE)
_BONUS = re.compile(r"\bbonus\b\D*(\d+)\s*:\s*(\d+)", re.IGNORECASE)
_MATTERS = re.compile(r"\bsplit\b|sub-?\s*division|consolidation|\bbonus\b", re.IGNORECASE)
_NOT_SHARES = re.compile(r"debenture|preference|\bncd\b|\bncrps\b", re.IGNORECASE)

FetchList = Callable[[date, date], bytes]


@dataclass(frozen=True, slots=True)
class ActionList:
    actions: list[tuple[ShareAction, str]]
    """Each with its type, ``split`` or ``bonus``."""
    unread: list[str]
    """Splits and bonuses whose terms could not be read, as ``SYMBOL on day``."""


def http_actions(timeout: float = 30.0) -> FetchList:
    """NSE answers only a visitor of its page, so that is opened first for its cookies."""

    def fetch(start: date, end: date) -> bytes:
        headers = {"User-Agent": "Mozilla/5.0 (compatible; trading-harness)", "Accept": "*/*"}
        with httpx.Client(headers=headers, timeout=timeout, follow_redirects=True) as client:
            client.get(_PAGE).raise_for_status()
            days = {"from_date": f"{start:%d-%m-%Y}", "to_date": f"{end:%d-%m-%Y}"}
            answer = client.get(_LIST, params={"index": "equities", **days})
            answer.raise_for_status()
            return answer.content

    return fetch


def read_actions(blob: bytes) -> ActionList:
    """Raises ``ValueError`` when it is not a list of corporate actions."""
    try:
        rows: Any = json.loads(blob)
    except ValueError:
        raise ValueError("NSE did not send a list of corporate actions.") from None
    if not isinstance(rows, list):
        raise ValueError("NSE did not send a list of corporate actions.")
    actions: list[tuple[ShareAction, str]] = []
    unread: list[str] = []
    for row in rows:
        if not isinstance(row, dict) or row.get("series") not in ("EQ", "BE", None):
            continue
        subject, symbol = str(row.get("subject", "")), str(row.get("symbol", "")).strip().upper()
        if not _MATTERS.search(subject) or _NOT_SHARES.search(subject):
            continue
        try:
            ex_date = datetime.strptime(str(row.get("exDate")), "%d-%b-%Y").date()
        except ValueError:
            unread.append(f"{symbol} without an ex-date")
            continue
        found = _terms(subject)
        # A split and a bonus on one day would need both, and a wrong ratio is worse than none.
        if not symbol or len(found) != 1:
            unread.append(f"{symbol} on {ex_date}")
            continue
        ((kind, ratio),) = found
        actions.append((ShareAction(symbol=symbol, ex_date=ex_date, ratio=ratio), kind))
    return ActionList(actions, unread)


def _terms(subject: str) -> list[tuple[str, float]]:
    found = []
    if match := _SPLIT.search(subject):
        old, new = float(match[1]), float(match[2])
        if old > 0 and new > 0 and old != new:
            found.append(("split", old / new))
    if match := _BONUS.search(subject):
        free, held = int(match[1]), int(match[2])
        if free > 0 and held > 0:
            found.append(("bonus", (free + held) / held))
    both = "bonus" in subject.lower() and re.search(r"split|division", subject, re.IGNORECASE)
    return [] if both and len(found) == 1 else found


__all__ = ["ActionList", "FetchList", "http_actions", "read_actions"]
