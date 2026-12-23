"""The outbox: a notification is saved with the change that caused it, then sent later.

Saving and sending are separate so that a crash can't lose an alert that has already fired, and
so that a slow channel never holds up the code that raised it.
"""

from __future__ import annotations

import sqlite3
import unicodedata
import uuid
from collections.abc import Iterable
from typing import get_args

from ..clock import IST, Clock, from_us, to_us
from ..db import Database
from .base import Notification, Severity

TITLE_LIMIT = 200
BODY_LIMIT = 2_000
SAMPLE_PREFIX = "[SAMPLE] "

# Direction overrides can make text read as something else. Joiners stay: Hindi and emoji need them.
_DIRECTION_OVERRIDES = frozenset(map(chr, [*range(0x202A, 0x202F), *range(0x2066, 0x206A)]))


class Outbox:
    def __init__(self, db: Database, clock: Clock) -> None:
        self._db = db
        self._clock = clock

    def enqueue(
        self,
        *,
        dedupe_key: str,
        kind: str,
        title: str,
        body: str,
        severity: Severity,
        channels: Iterable[str],
        instrument_id: str | None = None,
        ref_id: str | None = None,
        is_sample: bool = False,
    ) -> str | None:
        """Save one notification and return its id, or None when ``dedupe_key`` is already saved.

        Inside an open ``db.transaction`` this commits or rolls back with the caller's own writes.
        Call ``Dispatcher.wake`` after that commit, not before it.
        """
        names = tuple(dict.fromkeys(channels))
        # Checked before any write, so a caller that catches the error can't commit half of it.
        if not dedupe_key:
            raise ValueError("dedupe_key is empty")
        if not names or not all(names):
            raise ValueError("at least one named channel is needed")
        if severity not in get_args(Severity):
            raise ValueError(f"unknown severity: {severity}")

        notification_id = uuid.uuid4().hex
        now_us = to_us(self._clock.now())
        with self._db.transaction(durable=True):
            added = self._db.execute(
                "INSERT INTO notifications(notification_id,dedupe_key,kind,title,body,severity,"
                "instrument_id,ref_id,is_sample,created_us) VALUES (?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(dedupe_key) DO NOTHING",
                (
                    notification_id,
                    dedupe_key,
                    kind,
                    _title(title, is_sample),
                    clean_text(body, BODY_LIMIT),
                    severity,
                    instrument_id,
                    ref_id,
                    int(is_sample),
                    now_us,
                ),
            )
            if not added:
                return None
            self._db.executemany(
                "INSERT INTO deliveries(notification_id,channel,status,next_attempt_us,updated_us)"
                " VALUES (?,?,'pending',?,?)",
                [(notification_id, name, now_us, now_us) for name in names],
            )
        return notification_id


def notification_from_row(row: sqlite3.Row) -> Notification:
    return Notification(
        notification_id=row["notification_id"],
        kind=row["kind"],
        title=row["title"],
        body=row["body"],
        severity=row["severity"],
        instrument_id=row["instrument_id"],
        ref_id=row["ref_id"],
        is_sample=bool(row["is_sample"]),
        created_at=from_us(row["created_us"]),
    )


def one_line(text: str, limit: int) -> str:
    """Text safe for a title or a mail header: no line breaks, no control characters."""
    return _clip(_printable(" ".join(text[: limit * 4].split())), limit)


def clean_text(text: str, limit: int) -> str:
    """Text safe for a body. Line breaks stay; other control characters go."""
    lines = text[: limit * 4].replace("\t", " ").splitlines()
    return _clip("\n".join(map(_printable, lines)).strip(), limit)


def as_text(notification: Notification) -> str:
    """Plain text for outside channels. The time shows how old a delayed message is."""
    raised = notification.created_at.astimezone(IST).strftime("%d %b %Y, %H:%M:%S IST")
    return f"{notification.title}\n{raised}\n\n{notification.body}".strip()


def as_fields(notification: Notification) -> dict[str, str | bool | None]:
    """For channels that send JSON. The texts are plain text, whatever a quoted headline holds."""
    return {
        "id": notification.notification_id,
        "kind": notification.kind,
        "severity": notification.severity,
        "title": notification.title,
        "body": notification.body,
        "instrument_id": notification.instrument_id,
        "ref_id": notification.ref_id,
        "is_sample": notification.is_sample,
        "created_at": notification.created_at.isoformat(),
    }


def _title(title: str, is_sample: bool) -> str:
    if is_sample and not title.startswith(SAMPLE_PREFIX):
        title = SAMPLE_PREFIX + title
    return one_line(title, TITLE_LIMIT)


def _printable(text: str) -> str:
    return "".join(
        c
        for c in text
        if c not in _DIRECTION_OVERRIDES and unicodedata.category(c) not in ("Cc", "Cs")
    )


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
