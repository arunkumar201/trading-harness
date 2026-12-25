"""Remembers which news and filings the alerts already had, so that each is handled once.

The engine itself refuses a second firing of one event. This keeps an event that fired nothing, such
as one that an alert's cooldown held back, from counting as new after a restart.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import timedelta

from ..clock import Clock, to_us
from ..db import Storage

_KEEP = timedelta(days=30)
"""Longer than any event stays new, see ``DAY_ONLY_AGE`` in ``engine``."""


class SeenEvents:
    def __init__(self, db: Storage, clock: Clock) -> None:
        self._db = db
        self._clock = clock

    def new(self, source: str, event_ids: Collection[str]) -> set[str]:
        """Those that were not handled yet. At the first look at a source, all of them are old."""
        rows = self._db.all("SELECT event_id FROM seen_events WHERE source=?", (source,))
        if not rows:
            self.handled(source, ["", *event_ids])
            return set()
        return set(event_ids) - {row["event_id"] for row in rows}

    def handled(self, source: str, event_ids: Collection[str]) -> None:
        if not event_ids:
            return
        now = self._clock.now()
        with self._db.transaction():
            self._db.executemany(
                "INSERT INTO seen_events VALUES (?,?,?) ON CONFLICT DO NOTHING",
                [(source, event_id, to_us(now)) for event_id in event_ids],
            )
            self._db.execute(
                "DELETE FROM seen_events WHERE source=? AND event_id<>'' AND seen_us<?",
                (source, to_us(now - _KEEP)),
            )
