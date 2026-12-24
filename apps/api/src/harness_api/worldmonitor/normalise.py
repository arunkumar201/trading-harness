"""Turns WorldMonitor payloads into our own small shapes.

Everything here comes from the open web by way of another service, so all text is untrusted:
it is stripped to plain characters, cut to length, and only http(s) links survive.
"""

from __future__ import annotations

import hashlib
import html
import math
import re
import unicodedata
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel

Category = Literal["news", "conflict", "economic", "disaster", "cyber", "other"]
Severity = Literal["low", "medium", "high", "unknown"]


class Event(BaseModel):
    id: str
    title: str
    category: Category
    severity: Severity
    country: str | None
    source: str
    url: str | None
    occurred_at: str | None


class Quote(BaseModel):
    symbol: str
    name: str | None
    asset_class: str
    price: float
    change_pct: float | None


_TAG = re.compile(r"<[^>]{0,2000}>")
_BAD_IN_URL = re.compile(r"[\s\x00-\x1f\x7f<>\"\\]")
_SPACE = re.compile(r"\s+")

# Every category in WorldMonitor's documentation is here, with a few close spellings.
_NEWS_CATEGORIES: dict[str, Category] = {
    "conflict": "conflict",
    "military": "conflict",
    "terrorism": "conflict",
    "protest": "conflict",
    "economy": "economic",
    "economic": "economic",
    "market": "economic",
    "markets": "economic",
    "trade": "economic",
    "disaster": "disaster",
    "environmental": "disaster",
    "cyber": "cyber",
    "crime": "news",
    "diplomatic": "news",
    "general": "news",
    "health": "news",
    "infrastructure": "news",
    "tech": "news",
}
_SEVERITIES: dict[str, Severity] = {
    "critical": "high",
    "high": "high",
    "elevated": "medium",
    "medium": "medium",
    "moderate": "medium",
    "low": "low",
    "info": "low",
}
# Conflict feeds name countries in words. These are the ones Indian markets watch most;
# a name that isn't here gives null, never a guess.
_COUNTRIES = {
    "india": "IN",
    "pakistan": "PK",
    "china": "CN",
    "bangladesh": "BD",
    "sri lanka": "LK",
    "nepal": "NP",
    "myanmar": "MM",
    "myanmar (burma)": "MM",
    "afghanistan": "AF",
    "iran": "IR",
    "iraq": "IQ",
    "israel": "IL",
    "palestine": "PS",
    "lebanon": "LB",
    "syria": "SY",
    "yemen": "YE",
    "yemen (north yemen)": "YE",
    "saudi arabia": "SA",
    "united arab emirates": "AE",
    "qatar": "QA",
    "kuwait": "KW",
    "oman": "OM",
    "egypt": "EG",
    "turkey": "TR",
    "russia": "RU",
    "russia (soviet union)": "RU",
    "ukraine": "UA",
    "united states": "US",
    "united states of america": "US",
    "united kingdom": "GB",
    "france": "FR",
    "germany": "DE",
    "japan": "JP",
    "south korea": "KR",
    "north korea": "KP",
    "taiwan": "TW",
    "indonesia": "ID",
    "australia": "AU",
    "brazil": "BR",
    "sudan": "SD",
    "nigeria": "NG",
    "ethiopia": "ET",
}


def clean_text(value: Any, limit: int = 240) -> str:
    if not isinstance(value, str):
        return ""
    # Unescape first, so "&lt;script&gt;" can't turn back into a tag after the tags are gone.
    text = _TAG.sub(" ", html.unescape(value[: limit * 20]))
    # Cc and Cf cover control characters, zero-width characters and text-direction overrides.
    text = "".join(
        ch if unicodedata.category(ch) not in ("Cc", "Cf", "Co", "Cs") else " " for ch in text
    )
    text = _SPACE.sub(" ", text).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def clean_url(value: Any) -> str | None:
    if (
        not isinstance(value, str)
        or len(value) > 2000
        or re.search(r"[\s\x00-\x1f\x7f<>\"\\]", value)
    ):
        return None
    try:
        parts = urlsplit(value)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host or "@" in parts.netloc:
        return None
    return value


def clean_time(value: Any) -> str | None:
    """Epoch milliseconds or an ISO string, as ISO in UTC."""
    try:
        if isinstance(value, bool):
            return None
        if isinstance(value, int | float):
            if value <= 0:
                return None
            return datetime.fromtimestamp(value / 1000, UTC).isoformat()
        if isinstance(value, str) and value:
            if value.isdigit():
                return clean_time(int(value))
            parsed = datetime.fromisoformat(value)
            return (
                (parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC))
                .astimezone(UTC)
                .isoformat()
            )
    except (ValueError, OverflowError, OSError):
        return None
    return None


def clean_country(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    name = str(value).strip()
    if re.fullmatch(r"[A-Za-z]{2}", name):
        return name.upper()
    return _COUNTRIES.get(name.lower())


def _severity(value: Any) -> Severity:
    if not isinstance(value, str):
        return "unknown"
    return _SEVERITIES.get(value.lower().rsplit("_", 1)[-1], "unknown")


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _rows(payload: dict[str, Any], section: str, field: str) -> Iterator[dict[str, Any]]:
    data = payload.get("data")
    part = data.get(section) if isinstance(data, dict) else None
    rows = part.get(field) if isinstance(part, dict) else None
    if isinstance(rows, list):
        yield from (row for row in rows if isinstance(row, dict))


def _event(
    row: dict[str, Any],
    *,
    title: Any,
    category: Category,
    severity: Severity,
    source: Any,
    url: Any,
    when: Any,
    country: Any = None,
) -> Event | None:
    text = clean_text(title)
    if not text:
        return None
    link = clean_url(url)
    occurred = clean_time(when)
    publisher = clean_text(source, 80) or "WorldMonitor"
    # Stories are stored under this id, once each. Upstream ids are not always present, and a story
    # may get another category later, so neither may change it.
    key = clean_text(row.get("id"), 120) or f"{text}|{link or occurred or ''}"
    digest = hashlib.sha256(f"{publisher}|{key}".encode()).hexdigest()[:16]
    return Event(
        id=digest,
        title=text,
        category=category,
        severity=severity,
        country=clean_country(country),
        source=publisher,
        url=link,
        occurred_at=occurred,
    )


def news_events(
    payload: dict[str, Any], unknown: dict[str, str] | None = None
) -> Iterator[Event | None]:
    """``unknown`` collects event id -> category word, for each word we have no place for."""
    for row in _rows(payload, "insights", "topStories"):
        word = str(row.get("category") or "general").strip().lower()
        event = _event(
            row,
            title=row.get("primaryTitle"),
            category=_NEWS_CATEGORIES.get(word, "other"),
            severity=_severity(row.get("threatLevel")),
            source=row.get("primarySource"),
            url=row.get("primaryLink"),
            when=row.get("pubDate"),
            country=row.get("countryCode"),
        )
        if event is not None and unknown is not None and word not in _NEWS_CATEGORIES:
            unknown[event.id] = clean_text(word, 40)
        yield event


def _quake_severity(magnitude: float | None) -> Severity:
    if magnitude is None:
        return "unknown"
    return "high" if magnitude >= 6.5 else "medium" if magnitude >= 5.5 else "low"


def disaster_events(payload: dict[str, Any]) -> Iterator[Event | None]:
    for row in _rows(payload, "earthquakes", "earthquakes"):
        magnitude = _number(row.get("magnitude"))
        size = f"M{magnitude:.1f} earthquake" if magnitude is not None else "Earthquake"
        place = clean_text(row.get("place"), 160)
        yield _event(
            row,
            title=f"{size}: {place}" if place else size,
            category="disaster",
            severity=_quake_severity(magnitude),
            source=row.get("source") or "Earthquake feed",
            url=row.get("sourceUrl"),
            when=row.get("occurredAt"),
        )
    for row in _rows(payload, "events", "events"):
        if row.get("closed") is True:
            continue
        yield _event(
            row,
            title=row.get("title"),
            category="disaster",
            severity="unknown",
            source=row.get("sourceName") or "Natural hazard feed",
            url=row.get("sourceUrl"),
            when=row.get("date"),
            country=row.get("country"),
        )


def _death_severity(deaths: float | None) -> Severity:
    if deaths is None:
        return "unknown"
    return "high" if deaths >= 25 else "medium" if deaths >= 5 else "low"


def conflict_events(payload: dict[str, Any]) -> Iterator[Event | None]:
    for row in _rows(payload, "ucdp-events", "events"):
        sides = [clean_text(row.get(side), 70) for side in ("sideA", "sideB")]
        country = clean_text(row.get("country"), 60)
        fight = " and ".join(side for side in sides if side) or "Armed conflict"
        deaths = _number(row.get("deathsBest"))
        yield _event(
            row,
            title=f"{fight}{f' in {country}' if country else ''}"
            + (f", {deaths:.0f} reported deaths" if deaths else ""),
            category="conflict",
            severity=_death_severity(deaths),
            source="UCDP",
            url=None,
            when=row.get("dateStart"),
            country=row.get("country"),
        )
    for row in _rows(payload, "events", "events"):
        urls = row.get("sourceUrls")
        sources = row.get("sources")
        yield _event(
            row,
            title=row.get("title") or row.get("summary"),
            category="conflict",
            severity=_severity(row.get("severity")),
            source=sources[0] if isinstance(sources, list) and sources else "Unrest feed",
            url=urls[0] if isinstance(urls, list) and urls else None,
            when=row.get("occurredAt"),
            country=row.get("country"),
        )


def merge(groups: Iterable[Iterable[Event | None]], per_group: int = 60) -> list[Event]:
    """Newest first, without repeats. Undated events go last."""
    seen: dict[str, Event] = {}
    for group in groups:
        taken = 0
        for event in group:
            if event is None or event.id in seen:
                continue
            seen[event.id] = event
            taken += 1
            if taken == per_group:
                break
    return sorted(seen.values(), key=lambda e: e.occurred_at or "", reverse=True)


_QUOTE_SECTIONS = (
    ("stocks-bootstrap", "quotes", "equity"),
    ("commodities-bootstrap", "quotes", "commodity"),
    ("crypto", "quotes", "crypto"),
    ("gulf-quotes", "quotes", "gulf"),
)


def quotes(payload: dict[str, Any]) -> list[Quote]:
    out: list[Quote] = []
    for section, field, asset_class in _QUOTE_SECTIONS:
        for row in _rows(payload, section, field):
            symbol = clean_text(row.get("symbol"), 24)
            price = _number(row.get("price"))
            if symbol and price is not None:
                out.append(
                    Quote(
                        symbol=symbol,
                        name=clean_text(row.get("name"), 80) or None,
                        asset_class=asset_class,
                        price=price,
                        change_pct=_number(row.get("change")),
                    )
                )
    return out


def sentiment(payload: dict[str, Any]) -> dict[str, Any] | None:
    data = payload.get("data")
    part = data.get("fear-greed") if isinstance(data, dict) else None
    if not isinstance(part, dict):
        return None
    inner = part.get("composite")
    row = inner if isinstance(inner, dict) else part
    score = _number(row.get("score"))
    if score is None:
        return None
    return {"score": score, "label": clean_text(row.get("label"), 40) or None}
