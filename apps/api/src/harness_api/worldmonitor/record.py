"""Saves what a self-hosted WorldMonitor answers, and a cleaned copy to commit as test data.

    uv run --all-packages python -m harness_api.worldmonitor.record   (from the repository root)

The real answers stay in ``data/``, which git ignores. The cleaned copy is built from a list of
the fields the app reads, so anything else, such as a token or a new field, never reaches it.
Every headline, name, id, link and number in it is made up.
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import orjson

from harness_api.settings import Settings
from harness_api.worldmonitor import normalise
from harness_api.worldmonitor.client import McpClient, UpstreamError
from harness_api.worldmonitor.connector import EVENT_FEEDS, QUOTE_FEED, READERS

ROOT = Path(__file__).resolve().parents[5]
RAW_FILE = ROOT / "data" / "worldmonitor-record" / "raw.json"
CLEANED_FILE = ROOT / "apps" / "api" / "tests" / "worldmonitor_answers.json"

_QUOTE = {"symbol": "symbol", "name": "name", "price": "number", "change": "number"}
# (section, list) -> the fields the normaliser reads, and what kind of value each holds.
_LISTS: dict[tuple[str, str], dict[str, str]] = {
    ("insights", "topStories"): {
        "id": "id",
        "primaryTitle": "headline",
        "primarySource": "source",
        "primaryLink": "link",
        "pubDate": "time",
        "category": "category",
        "threatLevel": "level",
        "countryCode": "country",
    },
    ("earthquakes", "earthquakes"): {
        "id": "id",
        "place": "place",
        "magnitude": "number",
        "occurredAt": "time",
        "source": "source",
        "sourceUrl": "link",
    },
    ("events", "events"): {  # natural hazards and unrest share this name
        "id": "id",
        "title": "headline",
        "summary": "headline",
        "closed": "flag",
        "severity": "level",
        "country": "country",
        "date": "time",
        "occurredAt": "time",
        "sourceName": "source",
        "sourceUrl": "link",
        "sources": "source list",
        "sourceUrls": "link list",
    },
    ("ucdp-events", "events"): {
        "id": "id",
        "country": "country",
        "sideA": "side",
        "sideB": "side",
        "deathsBest": "number",
        "dateStart": "time",
    },
    ("stocks-bootstrap", "quotes"): _QUOTE,
    ("commodities-bootstrap", "quotes"): _QUOTE,
    ("crypto", "quotes"): _QUOTE,
    ("gulf-quotes", "quotes"): _QUOTE,
}
_STAND_INS = {
    "id": "id-{}",
    "headline": "Made-up headline {}",
    "source": "Made-up source {}",
    "place": "Made-up place {}",
    "side": "Made-up side {}",
    "name": "Made-up name {}",
    "symbol": "SYM{}",
    "link": "https://example.invalid/{}",
}
_MOODS = {"extreme fear", "fear", "neutral", "greed", "extreme greed"}
_DROP = object()


class _Cleaner:
    def __init__(self) -> None:
        self._made: dict[str, dict[str, str]] = {}
        self._numbers = 0
        self.dropped: set[str] = set()
        """Names, never values, of what was left out."""

    def _stand_in(self, kind: str, original: str) -> str:
        # The same text always gets the same stand-in, so repeated stories stay repeated.
        made = self._made.setdefault(kind, {})
        return made.setdefault(original, _STAND_INS[kind].format(len(made) + 1))

    def _value(self, kind: str, value: Any) -> Any:
        if value is None or value == "":
            return value
        if kind.endswith(" list"):
            if not isinstance(value, list):
                return _DROP
            items = (self._value(kind.removesuffix(" list"), item) for item in value)
            return [item for item in items if item is not _DROP]
        if kind == "flag":
            return value if isinstance(value, bool) else _DROP
        number = isinstance(value, int | float) and not isinstance(value, bool)
        if kind == "number":
            if not number:
                return _DROP
            # Real prices and counts are third-party data too. A whole number stays whole.
            self._numbers += 1
            made = self._numbers % 9 + 1 + (0.5 if isinstance(value, float) else 0)
            return -made if value < 0 else made
        if kind == "time" and number:
            return value
        if not isinstance(value, str):
            return _DROP
        if kind == "time":
            return value if normalise.clean_time(value) else "not-a-time"
        if kind == "country":
            return value if normalise.clean_country(value) else "Made-up country"
        if kind == "category":
            known = value.strip().lower() in normalise._NEWS_CATEGORIES
            return value if known else "made-up-category"
        if kind == "level":
            word = re.sub(r"^(SEVERITY|THREAT)_LEVEL_", "", value).lower()
            known = word in normalise._SEVERITIES or word == "unspecified"
            return value if known else "made-up-level"
        if kind == "mood":
            return value if value.lower() in _MOODS else "Made-up mood"
        if kind == "link":
            return self._stand_in(kind, value) if normalise.clean_url(value) else "not-a-link"
        return self._stand_in(kind, value) if normalise.clean_text(value) else ""

    def _fields(self, where: str, kinds: dict[str, str], row: dict[str, Any]) -> dict[str, Any]:
        out = {}
        for name, value in row.items():
            kind = kinds.get(name)
            cleaned = _DROP if kind is None else self._value(kind, value)
            if cleaned is _DROP:
                self._drop(where, name)
            else:
                out[name] = cleaned
        return out

    def _drop(self, where: str, name: str) -> None:
        if re.fullmatch(r"[A-Za-z_-]{1,40}", name):
            self.dropped.add(f"{where}.{name}" if where else name)

    def _mood(self, part: dict[str, Any]) -> dict[str, Any]:
        rest = {name: value for name, value in part.items() if name != "composite"}
        out = self._fields("fear-greed", {"score": "number", "label": "mood"}, rest)
        if isinstance(part.get("composite"), dict):
            out["composite"] = self._mood(part["composite"])
        return out

    def answer(self, reply: dict[str, Any]) -> dict[str, Any]:
        envelope = {name: value for name, value in reply.items() if name != "data"}
        out = self._fields("", {"cached_at": "time", "stale": "flag"}, envelope)
        data = reply.get("data")
        if not isinstance(data, dict):
            return out
        out["data"] = {}
        for section, part in data.items():
            if section == "fear-greed" and isinstance(part, dict):
                out["data"][section] = self._mood(part)
                continue
            if not isinstance(part, dict) or section not in {name for name, _ in _LISTS}:
                self._drop("data", section)
                continue
            kept = out["data"][section] = {}
            for name, rows in part.items():
                kinds = _LISTS.get((section, name))
                if kinds is None or not isinstance(rows, list):
                    self._drop(section, name)
                    continue
                kept[name] = [
                    self._fields(f"{section}.{name}", kinds, row)
                    for row in rows
                    if isinstance(row, dict)
                ]
        return out


def clean(answers: dict[str, Any]) -> tuple[dict[str, Any], set[str]]:
    """``answers`` by feed name. Returns the copy fit to commit, and the names it left out."""
    cleaner = _Cleaner()
    cleaned = {label: cleaner.answer(reply) for label, reply in answers.items()}
    return cleaned, cleaner.dropped


async def fetch(client: McpClient) -> dict[str, Any]:
    """The answers to the same calls the app makes, by feed name."""
    answers = {}
    for tool, arguments, label in (*EVENT_FEEDS, QUOTE_FEED):
        try:
            answers[label] = await client.call_tool(tool, arguments)
        except UpstreamError as error:
            raise UpstreamError(f"{label}: {error}") from None
    return answers


def _write(path: Path, content: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(orjson.dumps(content, option=orjson.OPT_INDENT_2 | orjson.OPT_APPEND_NEWLINE))


def save(
    answers: dict[str, Any], raw_file: Path, cleaned_file: Path, *, commits: tuple[str, str]
) -> tuple[bool, str]:
    """Write both copies, and say what to paste into the pull request.

    With no events or no quotes the cleaned file is left as it was, and the first value is False.
    """
    today = datetime.now(UTC).date().isoformat()
    app_commit, worldmonitor_commit = commits
    lines = [f"Date: {today}", f"App commit: {app_commit}"]
    lines.append(f"WorldMonitor commit: {worldmonitor_commit}")
    groups = []
    for tool, _, label in EVENT_FEEDS:
        events = [event for event in READERS[tool](answers[label]) if event is not None]
        groups.append(events)
        old = " (WorldMonitor says out of date)" if answers[label].get("stale") else ""
        lines.append(f"{label}: {len(events)} events{old}")
    total = len(normalise.merge(groups))
    lines.append(f"All, without repeats: {total} events")
    quotes = len(normalise.quotes(answers[QUOTE_FEED[2]]))
    lines.append(f"Quotes: {quotes}")

    _write(raw_file, answers)
    cleaned, dropped = clean(answers)
    note = (
        f"Recorded {today} from a self-hosted WorldMonitor ({worldmonitor_commit}), then cleaned "
        "by harness_api.worldmonitor.record: every headline, name, id and link is made up."
    )
    worked = bool(total and quotes)
    if worked:
        _write(cleaned_file, {"note": note, "answers": cleaned})
    else:
        lines.append(
            "No events or no quotes, so the test data was not replaced. The first data load takes "
            "several minutes: try again, and compare the names below if it stays empty."
        )
    lines.append(f"\nLeft out of the cleaned copy (names only): {', '.join(sorted(dropped))}")
    return worked, "\n".join(lines)


def _address(url: str) -> str:
    # As scripts/dev.sh does: the saved address is the one containers use.
    if url == "http://worldmonitor:8080":
        return f"http://localhost:{os.environ.get('WM_PORT', '3000')}"
    return url


def _commits() -> tuple[str, str]:
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    script = (ROOT / "scripts" / "worldmonitor.sh").read_text()
    pinned = re.search(r"^COMMIT=(\w+)$", script, re.MULTILINE)
    return head, pinned[1] if pinned else "unknown"


async def _fetch_from(url: str, key: str | None) -> dict[str, Any]:
    client = McpClient(url, key, timeout=30)
    try:
        return await fetch(client)
    finally:
        await client.close()


def main() -> None:
    settings = Settings()
    if settings.worldmonitor_url is None:
        sys.exit("WORLDMONITOR_URL is empty. Run scripts/worldmonitor.sh start first.")
    key = settings.worldmonitor_api_key
    try:
        answers = asyncio.run(
            _fetch_from(
                _address(settings.worldmonitor_url), key.get_secret_value() if key else None
            )
        )
    except UpstreamError as error:
        sys.exit(str(error))
    worked, summary = save(answers, RAW_FILE, CLEANED_FILE, commits=_commits())
    sys.stdout.write(f"{summary}\n")
    sys.exit(0 if worked else 1)


if __name__ == "__main__":
    main()
