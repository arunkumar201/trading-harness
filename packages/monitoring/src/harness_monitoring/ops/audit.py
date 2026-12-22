"""Append-only audit log: who did what, when."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ..chain import GENESIS, canonical_json, chain_hash
from ..clock import Clock, from_us, to_us
from ..db import Database


@dataclass(frozen=True, slots=True)
class AuditEntry:
    seq: int
    at: datetime
    actor: str
    action: str
    object_id: str
    detail: dict[str, Any]


class AuditLog:
    def __init__(self, db: Database, clock: Clock) -> None:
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
            "SELECT * FROM audit_log WHERE (?1 IS NULL OR object_id=?1)"
            " AND (?2 IS NULL OR seq<?2) ORDER BY seq DESC LIMIT ?3",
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
        prev = GENESIS
        for r in self._db.all("SELECT * FROM audit_log ORDER BY seq"):
            row = _row(r["at_us"], r["actor"], r["action"], r["object_id"], r["detail"])
            if r["prev_hash"] != prev or r["hash"] != chain_hash(prev, row):
                return int(r["seq"])
            prev = r["hash"]
        return None


def _row(at_us: int, actor: str, action: str, object_id: str, detail: str) -> dict[str, Any]:
    return {
        "at_us": at_us,
        "actor": actor,
        "action": action,
        "object_id": object_id,
        "detail": detail,
    }
