"""Append-only audit log: who did what, when.

This one is for alerts and forecasts, in the monitoring database. Orders, trading states and logins
are in the app's own, see ``harness_api.audit``.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from collections.abc import Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from ..chain import GENESIS, canonical_json, chain_hash
from ..clock import Clock, from_us, to_us
from ..db import Row, Storage


@dataclass(frozen=True, slots=True)
class AuditEntry:
    seq: int
    at: datetime
    actor: str
    action: str
    object_id: str
    detail: dict[str, Any]


class AuditLog:
    def __init__(self, db: Storage, clock: Clock) -> None:
        self._db = db
        self._clock = clock

    def record(
        self, actor: str, action: str, object_id: str, detail: Mapping[str, Any] | None = None
    ) -> None:
        """Add one entry. Call it inside the transaction of the change it describes."""
        body = canonical_json(dict(detail or {}))
        at_us = to_us(self._clock.now())
        with self._db.transaction(durable=True):
            last = self._db.one("SELECT hash FROM audit_log ORDER BY seq DESC LIMIT 1")
            prev = last["hash"] if last else GENESIS
            digest = chain_hash(prev, _row(at_us, actor, action, object_id, body))
            self._db.execute(
                "INSERT INTO audit_log(at_us,actor,action,object_id,detail,prev_hash,hash)"
                " VALUES (?,?,?,?,?,?,?)",
                (at_us, actor, action, object_id, body, prev, digest),
            )

    def entries(
        self, *, object_id: str | None = None, before_seq: int | None = None, limit: int = 100
    ) -> list[AuditEntry]:
        """Newest first."""
        rows = self._db.all(
            "SELECT * FROM audit_log WHERE (object_id=?1 OR ?1 IS NULL)"
            " AND (seq<?2 OR ?2 IS NULL) ORDER BY seq DESC LIMIT ?3",
            (object_id, before_seq, limit),
        )
        return [
            AuditEntry(
                seq=r["seq"],
                at=from_us(r["at_us"]),
                actor=r["actor"],
                action=r["action"],
                object_id=r["object_id"],
                detail=json.loads(r["detail"]),
            )
            for r in rows
        ]

    def first_broken_seq(self) -> int | None:
        """Check the whole chain. None means that it is intact."""
        # First: a row that is added in the meantime is then no surprise.
        newest = self._db.last_number("audit_log")
        return _first_broken(self._db.all(_EVERY), newest)


_EVERY = "SELECT * FROM audit_log ORDER BY seq"


def _first_broken(rows: Sequence[Row], newest: int) -> int | None:
    """``newest`` is the last number that was given out, so rows missing at the end show too."""
    prev, last = GENESIS, 0
    for r in rows:
        row = _row(r["at_us"], r["actor"], r["action"], r["object_id"], r["detail"])
        if r["prev_hash"] != prev or r["hash"] != chain_hash(prev, row):
            return min(int(r["seq"]), last + 1)  # after a gap, the first missing row
        prev, last = r["hash"], int(r["seq"])
    return last + 1 if newest > last else None


def _row(at_us: int, actor: str, action: str, object_id: str, detail: str) -> dict[str, Any]:
    return {
        "at_us": at_us,
        "actor": actor,
        "action": action,
        "object_id": object_id,
        "detail": detail,
    }


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m harness_monitoring.ops.audit")
    verify = parser.add_subparsers(required=True).add_parser(
        "verify", help="check that no row was changed, removed or put in"
    )
    verify.add_argument("database", type=Path, help="the monitoring database, a SQLite file")
    path: Path = parser.parse_args(arguments).database
    if not path.is_file():
        parser.error(f"there is no file {path}")
    # Read only: a check must not create or migrate anything.
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        newest = connection.execute("SELECT seq FROM sqlite_sequence WHERE name='audit_log'")
        number = newest.fetchone()
        broken = _first_broken(
            connection.execute(_EVERY).fetchall(), 0 if number is None else number["seq"]
        )
    print("ok" if broken is None else f"BROKEN: row {broken} is the first that doesn't fit.")
    return 0 if broken is None else 1


if __name__ == "__main__":  # python -m harness_monitoring.ops.audit verify <file>
    raise SystemExit(main())
