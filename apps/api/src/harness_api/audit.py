"""The append-only audit log. Each row carries the hash of the row before it.

Changing, removing, inserting or reordering a row breaks the chain, and ``verify`` finds the place.
The database also refuses UPDATE and DELETE on these rows (migrations 0002 and 0006). Someone who
can drop that trigger and rewrite every later hash can still hide a change, so copy the newest hash
somewhere else from time to time if that matters to you.

    python -m harness_api.audit verify
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import orjson
from pydantic import BaseModel
from sqlalchemy import func, insert, select, update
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
    "target",  # the last one, see _hash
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
    if values["target"] is None:
        fields.pop()  # as it was before migration 0007, so older rows still fit
    return hashlib.sha256(previous.encode() + orjson.dumps(fields)).hexdigest()


@dataclass(frozen=True, slots=True)
class AuditCheck:
    ok: bool
    rows: int  # how many were read and fit
    broken_at: int | None = None  # the number of the first row that doesn't fit
    detail: str = "Every row fits the one before it."


class Audit:
    def __init__(self, code_version: str) -> None:
        self._code = code_version

    async def add(
        self,
        session: AsyncSession,
        action: str,
        *,
        target: str | None = None,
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
            "target": target,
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


def actor_of(row: AuditRow) -> str:
    """Who did it. Nobody is signed in yet at a login, so there the name is in what was recorded.

    A refused login stays ``anonymous``, with the name that was tried.
    """
    if row.actor != "anonymous" or row.after is None:
        return row.actor
    known = orjson.loads(row.after)
    kind = "session" if "session" in known else row.actor
    return ":".join(filter(None, (kind, known.get("user"), known.get("session"))))


def orders_of(row: AuditRow) -> list[dict[str, Any]]:
    """The paper orders that the change made or changed, as they were after it.

    For an order that was only drafted, the draft without an id. Rows from before drafts kept
    their order when they were thrown away have none. A stop or a change of limits is about the
    whole account, so the waiting orders that it cancelled are not listed.
    """
    if row.after is None or row.action.startswith(("trading.", "limits.")):
        return []
    known = orjson.loads(row.after)
    ticket = known.get("ticket")
    found = [{**ticket, "id": None}] if ticket else known.get("orders", [])
    return [{name: order[name] for name in ("id", "symbol", "side", "quantity")} for order in found]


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
    """Walk the whole chain and report the first row that was changed, removed or added.

    The head is read first and only rows up to it are compared with it, so rows that other
    processes write in the meantime are not mistaken for damage.
    """
    async with sessions() as session:
        head = (await session.execute(select(AuditHeadRow.seq, AuditHeadRow.hash))).one_or_none()
        if head is None:
            return AuditCheck(False, 0, detail="The row in audit_head is missing.")
        previous, count = GENESIS, 0
        while True:
            page = select(AuditRow).where(AuditRow.seq <= head.seq).order_by(AuditRow.seq)
            if count:  # the first page has no lower limit, to see a row numbered 0 or less
                page = page.where(AuditRow.seq > count)
            rows = (await session.scalars(page.limit(1000))).all()
            for row in rows:
                if row.seq <= count:
                    return _added(count, row.seq)
                if row.seq != count + 1:
                    return _missing(count)
                values = {name: getattr(row, name) for name in _FIELDS}
                if row.previous_hash != previous or not hmac.compare_digest(
                    row.hash, _hash(previous, values)
                ):
                    return _changed(count, row.seq)
                previous, count = row.hash, row.seq
            session.expunge_all()
            if len(rows) < 1000:
                break
        if count < head.seq:
            return _missing(count)
        if previous != head.hash:
            return _changed(count, count)
        # One statement, so it sees the rows and the head of the same moment.
        newest = select(AuditHeadRow.seq).scalar_subquery()
        extra = await session.scalar(select(func.min(AuditRow.seq)).where(AuditRow.seq > newest))
        if extra is not None:
            return _added(count, extra)
    return AuditCheck(True, count)


def _changed(good: int, seq: int) -> AuditCheck:
    return AuditCheck(False, good, seq, f"Row {seq} was changed, or one was put in before it.")


def _missing(good: int) -> AuditCheck:
    return AuditCheck(False, good, good + 1, f"Row {good + 1} is missing.")


def _added(good: int, seq: int) -> AuditCheck:
    return AuditCheck(False, good, seq, f"Row {seq} was not written by the app.")


async def _main() -> int:
    from harness_api.db import create_engine, create_sessions
    from harness_api.settings import Settings

    engine = create_engine(Settings().database_url.get_secret_value())
    try:
        check = await verify(create_sessions(engine))
    finally:
        await engine.dispose()
    print(f"{'ok' if check.ok else 'BROKEN'}: {check.rows} rows fit. {check.detail}")
    return 0 if check.ok else 1


if __name__ == "__main__":  # python -m harness_api.audit verify
    import asyncio

    raise SystemExit(asyncio.run(_main()))
