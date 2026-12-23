"""The append-only audit log. Each row carries the hash of the row before it.

Changing, removing or reordering a row breaks the chain, and ``verify`` finds the place. The
database also refuses UPDATE and DELETE on these rows (migration 0002). Someone who can drop that
trigger and rewrite every later hash can still hide a change, so copy the newest hash somewhere
else from time to time if that matters to you.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import orjson
from pydantic import BaseModel
from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.context import caller
from harness_api.db import AuditHeadRow, AuditRow, Sessions

GENESIS = "0" * 64
_FIELDS = (
    "seq",
    "at",
    "actor",
    "action",
    "before",
    "after",
    "reason",
    "limits_version",
    "code_version",
    "trace_id",
)


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return str(value)


def _text(value: Any) -> str | None:
    """Kept as text and not as JSONB, so the exact bytes that were hashed can be read back."""
    if value is None:
        return None
    return orjson.dumps(value, default=_jsonable, option=orjson.OPT_SORT_KEYS).decode()


def _hash(previous: str, values: dict[str, Any]) -> str:
    fields = [
        value.astimezone(UTC).isoformat(timespec="microseconds")
        if isinstance(value := values[name], datetime)
        else value
        for name in _FIELDS
    ]
    return hashlib.sha256(previous.encode() + orjson.dumps(fields)).hexdigest()


@dataclass(frozen=True, slots=True)
class AuditCheck:
    ok: bool
    rows: int
    broken_at: int | None = None  # the first row that doesn't fit
    detail: str = "Every row fits the one before it."


class Audit:
    def __init__(self, code_version: str) -> None:
        self._code = code_version

    async def add(
        self,
        session: AsyncSession,
        action: str,
        *,
        before: Any = None,
        after: Any = None,
        reason: str | None = None,
        limits_version: int | None = None,
    ) -> None:
        """Append one row in the caller's transaction, so it commits with the change it records.

        Moving the head row first takes a lock on it, which puts parallel writers in line.
        """
        who = caller()
        head = (
            await session.execute(
                update(AuditHeadRow)
                .where(AuditHeadRow.id == 1)
                .values(seq=AuditHeadRow.seq + 1)
                .returning(AuditHeadRow.seq, AuditHeadRow.hash)
            )
        ).one()
        values: dict[str, Any] = {
            "seq": head.seq,
            "at": datetime.now(UTC),
            "actor": who.actor,
            "action": action,
            "before": _text(before),
            "after": _text(after),
            "reason": reason,
            "limits_version": limits_version,
            "code_version": self._code,
            "trace_id": who.trace_id or None,
        }
        digest = _hash(head.hash, values)
        await session.execute(
            insert(AuditRow).values(**values, previous_hash=head.hash, hash=digest)
        )
        await session.execute(update(AuditHeadRow).where(AuditHeadRow.id == 1).values(hash=digest))


async def read_page(
    sessions: Sessions, *, before: int | None, limit: int
) -> tuple[list[AuditRow], int | None]:
    """Up to ``limit`` rows older than ``before``, newest first, and where the next page starts."""
    query = select(AuditRow).order_by(AuditRow.seq.desc()).limit(limit + 1)
    if before is not None:
        query = query.where(AuditRow.seq < before)
    async with sessions() as session:
        rows = list((await session.scalars(query)).all())
    return rows[:limit], rows[limit - 1].seq if len(rows) > limit else None


async def verify(sessions: Sessions) -> AuditCheck:
    """Walk the whole chain and report the first row that was changed, removed or added."""
    async with sessions() as session:
        previous, count = GENESIS, 0
        while True:
            rows = (
                await session.scalars(
                    select(AuditRow).where(AuditRow.seq > count).order_by(AuditRow.seq).limit(1000)
                )
            ).all()
            for row in rows:
                count += 1
                values = {name: getattr(row, name) for name in _FIELDS}
                if row.seq != count:
                    return AuditCheck(False, count - 1, count, f"Row {count} is missing.")
                if row.previous_hash != previous or not hmac.compare_digest(
                    row.hash, _hash(previous, values)
                ):
                    return AuditCheck(False, count, count, f"Row {count} was changed.")
                previous = row.hash
            session.expunge_all()
            if len(rows) < 1000:
                break
        head = (await session.execute(select(AuditHeadRow.seq, AuditHeadRow.hash))).one()
    if (head.seq, head.hash) != (count, previous):
        return AuditCheck(False, count, count + 1, f"Rows after {count} are missing.")
    return AuditCheck(True, count)


async def _main() -> int:
    from harness_api.db import create_engine, create_sessions
    from harness_api.settings import Settings

    engine = create_engine(Settings().database_url.get_secret_value())
    try:
        check = await verify(create_sessions(engine))
    finally:
        await engine.dispose()
    print(f"{'ok' if check.ok else 'BROKEN'}: {check.rows} rows. {check.detail}")
    return 0 if check.ok else 1


if __name__ == "__main__":  # python -m harness_api.audit
    import asyncio

    raise SystemExit(asyncio.run(_main()))
