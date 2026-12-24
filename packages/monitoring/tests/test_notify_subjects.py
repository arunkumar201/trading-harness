"""What a message is about, and an inbox that leaves some subjects out."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from alert_support import Desk
from harness_monitoring.alerts.rules import AlertSpec
from harness_monitoring.calendar import SessionCalendar
from harness_monitoring.clock import ManualClock
from harness_monitoring.notify.base import Notification
from harness_monitoring.notify.inapp import IN_APP, InAppChannel
from harness_monitoring.notify.outbox import Outbox, notification_from_row
from harness_monitoring.notify.subjects import _TRIGGERS, SUBJECTS

UP = {"kind": "price_level", "side": "above", "level": 100}


@pytest.fixture
def inbox(db_path: Path, calendar: SessionCalendar, clock: ManualClock) -> InAppChannel:
    """One message each about a price and a forecast, and a system message."""
    desk = Desk(db_path, calendar, clock)
    # A name can hold anything, also what the other subject's rule looks like.
    desk.add(UP, name='"kind":"daily_loss"')
    assert desk.send(101)
    for kind in ("thesis", "system"):
        Outbox(desk.db, clock).enqueue(
            dedupe_key=kind, kind=kind, title=kind, body="", severity="info", channels=[IN_APP]
        )
    found = InAppChannel(desk.db, clock)
    rows = desk.db.all("SELECT * FROM notifications ORDER BY rowid")
    messages: list[Notification] = [notification_from_row(row) for row in rows]
    for message in messages:
        asyncio.run(found.send(message))
    return found


def test_each_message_says_what_it_is_about(inbox: InAppChannel) -> None:
    assert [item.subject for item in inbox.after(0)] == ["price", "forecast", None]
    assert inbox.newest() == 3


@pytest.mark.parametrize(
    ("hidden", "left"),
    [
        ([], ["price", "forecast", None]),
        (["price"], ["forecast", None]),
        (["forecast", "news"], ["price", None]),
        (["account"], ["price", "forecast", None]),  # nobody can hide it
        (list(SUBJECTS), [None]),
    ],
)
def test_an_inbox_without_some_subjects(
    inbox: InAppChannel, hidden: list[str], left: list[str | None]
) -> None:
    assert [item.subject for item in inbox.list(hidden=hidden)][::-1] == left
    assert inbox.unread_count(hidden=hidden) == len(left)
    assert len(inbox.list(hidden=hidden, unread_only=True, limit=1, before_seq=4)) == 1


def test_every_trigger_has_a_subject() -> None:
    kinds = AlertSpec.model_json_schema()["properties"]["trigger"]["discriminator"]["mapping"]
    assert set(kinds) == set(_TRIGGERS)
