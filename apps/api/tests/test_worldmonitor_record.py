"""The normaliser on the cleaned WorldMonitor answers, and the cleaner that makes them."""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from api_support import NEWS, FakeWorldMonitor
from harness_api.worldmonitor import normalise
from harness_api.worldmonitor.client import McpClient, UpstreamError
from harness_api.worldmonitor.connector import EVENT_FEEDS, QUOTE_FEED, READERS
from harness_api.worldmonitor.record import clean, fetch, save

ANSWERS: dict[str, Any] = json.loads(
    (Path(__file__).parent / "worldmonitor_answers.json").read_text()
)["answers"]


def read(answers: dict[str, Any]) -> list[normalise.Event]:
    groups = [READERS[tool](answers[label]) for tool, _, label in EVENT_FEEDS]
    return normalise.merge(groups)


def rows(value: Any) -> Iterator[dict[str, Any]]:
    """Every object in every list."""
    if isinstance(value, dict):
        for inner in value.values():
            yield from rows(inner)
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                yield item
            yield from rows(item)


def test_the_cleaned_answers_are_read() -> None:
    events = read(ANSWERS)
    assert events and normalise.quotes(ANSWERS["quotes"])
    assert all(e.url is None or e.url.startswith("https://example.invalid/") for e in events)


def test_the_committed_answers_hold_nothing_the_cleaner_would_change() -> None:
    assert clean(ANSWERS) == (ANSWERS, set())


def test_a_missing_or_unknown_field_never_stops_the_reading() -> None:
    answers = copy.deepcopy(ANSWERS)
    for row in list(rows(answers)):
        for name in list(row):
            value = row.pop(name)
            read(answers)
            normalise.quotes(answers["quotes"])
            row[name] = {"new": "shape"}
            read(answers)
            normalise.quotes(answers["quotes"])
            row[name] = value
        row["fieldFromANewRelease"] = [1]
    assert read(answers) == read(ANSWERS)
    for answer in answers.values():
        answer["data"] = {"sectionFromANewRelease": {}}
    assert read(answers) == [] and normalise.quotes(answers["quotes"]) == []
    assert normalise.sentiment(answers["quotes"]) is None


def test_no_secret_or_real_text_survives_cleaning() -> None:
    planted = "PLANTED-token"
    headline = "Reliance shares jump after refinery deal"
    story = {
        "primaryTitle": headline,
        "primarySource": planted,
        "primaryLink": f"https://internal-host.example/a?key={planted}",
        "pubDate": planted,
        "category": planted,
        "threatLevel": f"{planted}_high",
        "countryCode": planted,
        "memberTitles": [headline],
        "apiKey": planted,
        "id": planted,
    }
    wrong_types = {"primaryTitle": {"k": planted}, "pubDate": [planted], "category": [planted]}
    reply = {
        "cached_at": planted,
        "stale": planted,
        "panelRequest": {"token": planted},
        "data": {
            "insights": {"topStories": [story, wrong_types, planted], "cursor": planted},
            "account": {"email": planted},
            "events": {"events": [{"sources": [planted, {"k": planted}], "sourceUrls": planted}]},
            "crypto": {"quotes": [{"symbol": planted, "name": headline, "price": planted}]},
            "fear-greed": {"label": planted, "composite": {"label": headline, "note": planted}},
        },
    }
    cleaned, dropped = clean({"news": reply})
    text = json.dumps(cleaned)
    for secret in (planted, "PLANTED", "Reliance", "internal-host"):
        assert secret not in text
    assert cleaned["news"]["data"]["insights"]["topStories"][0]["primaryTitle"] == (
        "Made-up headline 1"
    )
    assert {"panelRequest", "data.account", "insights.topStories.apiKey"} <= dropped
    assert planted not in " ".join(dropped)


def test_no_real_number_survives_cleaning() -> None:
    data = {
        "stocks-bootstrap": {"quotes": [{"symbol": "X", "price": 2471.35, "change": -18.6}]},
        "earthquakes": {"earthquakes": [{"magnitude": 6.3}]},
        "ucdp-events": {"events": [{"deathsBest": 412}]},
    }
    cleaned, _ = clean({"news": {"data": data}})
    text = json.dumps(cleaned)
    for real in ("2471.35", "18.6", "6.3", "412"):
        assert real not in text
    assert clean(cleaned)[0] == cleaned


async def test_recording_keeps_the_real_answers_and_a_cleaned_copy(tmp_path: Path) -> None:
    client = McpClient("http://wm.test", "wm_key", transport=FakeWorldMonitor())
    answers = await fetch(client)
    await client.close()
    assert list(answers) == [*(label for _, _, label in EVENT_FEEDS), QUOTE_FEED[2]]

    raw, cleaned = tmp_path / "raw.json", tmp_path / "cleaned.json"
    worked, summary = save(answers, raw, cleaned, commits=("app1", "wm1"))
    real = NEWS["data"]["insights"]["topStories"][1]["primaryTitle"]  # type: ignore[index]
    assert worked and real in raw.read_text() and real not in cleaned.read_text()
    saved = json.loads(cleaned.read_text())
    assert saved["note"].startswith("Recorded ")
    # The same stories, so the same number of events, with repeats still repeats.
    assert len(read(saved["answers"])) == len(read(answers)) == 4
    for line in ("App commit: app1", "WorldMonitor commit: wm1", "without repeats: 4 events"):
        assert line in summary
    assert "wm.test" not in summary and "wm_key" not in summary + raw.read_text()


def test_an_empty_recording_does_not_replace_the_test_data(tmp_path: Path) -> None:
    empty: dict[str, Any] = {label: {"data": {}} for label in ANSWERS}
    worked, summary = save(empty, tmp_path / "raw.json", tmp_path / "c.json", commits=("a", "w"))
    assert not worked and not (tmp_path / "c.json").exists() and "not replaced" in summary


async def test_a_failed_call_names_the_feed() -> None:
    client = McpClient("http://wm.test", None, transport=FakeWorldMonitor("unauthorized"))
    with pytest.raises(UpstreamError, match="news: WorldMonitor refused the key"):
        await fetch(client)
    await client.close()
