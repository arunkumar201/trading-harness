from __future__ import annotations

from typing import Any

import pytest

from harness_monitoring.clock import ManualClock
from harness_monitoring.db import Database
from harness_monitoring.notify.outbox import (
    BODY_LIMIT,
    TITLE_LIMIT,
    Outbox,
    as_text,
    clean_text,
    one_line,
)
from test_notify_support import delivery, enqueue, note
from test_notify_support import no_network as no_network


def _count(db: Database, table: str) -> int:
    row = db.one(f"SELECT COUNT(*) AS n FROM {table}")  # noqa: S608
    assert row is not None
    return int(row["n"])


def test_enqueue_adds_one_pending_row_for_each_channel(db: Database, clock: ManualClock) -> None:
    nid = enqueue(db, clock, "in_app", "telegram", "in_app")
    assert _count(db, "deliveries") == 2
    assert delivery(db, nid, "telegram")["status"] == "pending"


def test_a_repeated_key_adds_nothing(db: Database, clock: ManualClock) -> None:
    enqueue(db, clock)
    again = Outbox(db, clock).enqueue(
        dedupe_key="k1", kind="alert", title="t", body="b", severity="info", channels=["other"]
    )
    assert again is None
    assert (_count(db, "notifications"), _count(db, "deliveries")) == (1, 1)


def test_it_rolls_back_with_the_caller(db: Database, clock: ManualClock) -> None:
    with pytest.raises(RuntimeError), db.transaction():
        enqueue(db, clock)
        raise RuntimeError("the firing could not be saved")
    assert (_count(db, "notifications"), _count(db, "deliveries")) == (0, 0)
    enqueue(db, clock)  # the key is free again


@pytest.mark.parametrize(
    "bad", [{"channels": []}, {"channels": [""]}, {"severity": "loud"}, {"dedupe_key": ""}]
)
def test_bad_input_writes_nothing_even_if_the_caller_goes_on(
    db: Database, clock: ManualClock, bad: dict[str, Any]
) -> None:
    good: dict[str, Any] = {
        "dedupe_key": "k", "kind": "alert", "title": "t", "body": "b",
        "severity": "info", "channels": ["in_app"],
    }  # fmt: skip
    with db.transaction(), pytest.raises(ValueError):
        Outbox(db, clock).enqueue(**(good | bad))
    assert _count(db, "notifications") == 0


def test_sample_titles_are_labelled_once(db: Database, clock: ManualClock) -> None:
    for key, title in (("a", "Price alert"), ("b", "[SAMPLE] Price alert"), ("c", "x" * 500)):
        Outbox(db, clock).enqueue(
            dedupe_key=key, kind="alert", title=title, body="", severity="info",
            channels=["in_app"], is_sample=True,
        )  # fmt: skip
    titles = [r["title"] for r in db.all("SELECT title FROM notifications ORDER BY rowid")]
    assert titles[:2] == ["[SAMPLE] Price alert"] * 2
    assert titles[2].startswith("[SAMPLE] x")
    assert len(titles[2]) == TITLE_LIMIT


def test_untrusted_text_is_cleaned_and_capped(db: Database, clock: ManualClock) -> None:
    enqueue(
        db,
        clock,
        title="Up\r\nBcc: x@y.z\x00\x1b[31m \u202egnp.exe\ud800",
        body="one\r\ntwo\x07\u2028three\tfour" + "z" * 9_000,
    )
    row = db.one("SELECT title, body FROM notifications")
    assert row is not None
    assert row["title"] == "Up Bcc: x@y.z[31m gnp.exe"
    assert row["body"].startswith("one\ntwo\nthree four")
    assert len(row["body"]) == BODY_LIMIT


def test_joiners_in_hindi_and_emoji_survive() -> None:
    text = "क्\u200dष 👩\u200d💻"
    assert one_line(text, 50) == text
    assert clean_text(text, 50) == text


def test_text_for_outside_channels_shows_the_time_it_was_raised(clock: ManualClock) -> None:
    assert as_text(note(clock)) == (
        "RELIANCE above 3000\n22 Dec 2026, 10:00:00 IST\n\nLast price 3001.50"
    )
