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
from datetime import UTC, date, datetime, time
from typing import Any, Literal

import orjson
from harness.calendar import IST
from pydantic import BaseModel
from sqlalchemy import ColumnElement, and_, func, insert, not_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.context import OWNER, caller
from harness_api.db import AuditHeadRow, AuditRow, Sessions
from harness_api.tenancy import across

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
    "target",
    "organisation_id",  # the last two, see _hash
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
    # As it was before migrations 0024 and 0007, so older rows still fit.
    if values["organisation_id"] is None:
        fields.pop()
        if values["target"] is None:
            fields.pop()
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
            "organisation_id": who.organisation_id,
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


# In these the target is the name of a user. In other ``account.`` actions it is a paper account.
_ABOUT_ONESELF = (
    "account.password",
    "account.two_step_on",
    "account.two_step_off",
    "account.recovery_codes",
    "account.export",
    "account.close",
)


def _is_about_target(action: str) -> bool:
    return action.startswith("user.") or action in _ABOUT_ONESELF


def user_of(row: AuditRow) -> str | None:
    """Whose account or sign-in it is about."""
    if _is_about_target(row.action):
        return row.target
    if row.after and (row.action.startswith("session.") or row.action == "account.refused"):
        name = orjson.loads(row.after).get("user")
        return str(name) if name else None
    return None


def user_change_of(row: AuditRow) -> dict[str, Any] | None:
    """What was done to that user, when one was added, changed or removed."""
    if row.action not in ("user.add", "user.change", "user.remove"):
        return None
    before = orjson.loads(row.before) if row.before else {}
    after = orjson.loads(row.after) if row.after else {}
    done = []
    if before and after and before.get("disabled") != after.get("disabled"):
        done.append("turned_off" if after.get("disabled") else "turned_on")
    if after.get("password_changed"):
        done.append("new_password")
    if after.get("temporary_password"):
        done.append("temporary_password")
    if after.get("email_changed"):
        done.append("new_email")
    changed = before.get("role") != after.get("role")
    return {
        "role_before": before.get("role") if changed else None,
        "role_after": after.get("role") if changed else None,
        "done": done,
    }


def _like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def done_by(name: str) -> ColumnElement[bool]:
    """Rows of exactly this person. No name is the owner, or this computer without a login."""
    if name:
        return AuditRow.actor.like(f"session:{_like(name)}:%", escape="\\")
    nameless = and_(AuditRow.actor.like("session:%"), AuditRow.actor.not_like("session:%:%"))
    return or_(nameless, AuditRow.actor.startswith("local"))


def concerns(name: str) -> ColumnElement[bool]:
    """Rows that exactly this person did, or that are about their own login."""
    if not name:
        return done_by(name)
    in_json = _like(orjson.dumps(name).decode())
    return or_(
        done_by(name),
        and_(
            or_(AuditRow.action.startswith("user."), AuditRow.action.in_(_ABOUT_ONESELF)),
            AuditRow.target == name,
        ),
        and_(
            or_(AuditRow.action.startswith("session."), AuditRow.action == "account.refused"),
            AuditRow.after.like(f'%"user":{in_json}%', escape="\\"),
        ),
    )


def _involves(person: str) -> ColumnElement[bool]:
    """Rows that someone whose name starts with this did, or that are about them.

    ``owner`` also finds whoever signs in with the password from the settings, who has no name.
    """
    name = person.strip().lower()

    # As JSON writes it, so that a quote in what was typed can't reach into the next field.
    in_json = _like(orjson.dumps(name).decode()[1:-1])
    found = [
        AuditRow.actor.like(f"session:{_like(name)}%:%", escape="\\"),
        and_(
            or_(AuditRow.action.startswith("user."), AuditRow.action.in_(_ABOUT_ONESELF)),
            AuditRow.target.like(f"{_like(name)}%", escape="\\"),
        ),
        and_(
            or_(AuditRow.action.startswith("session."), AuditRow.action == "account.refused"),
            AuditRow.after.like(f'%"user":"{in_json}%', escape="\\"),
        ),
    ]
    if name == OWNER:
        nameless = and_(AuditRow.actor.like("session:%"), AuditRow.actor.not_like("session:%:%"))
        signs_in = and_(
            AuditRow.action.in_(("session.login", "session.logout")),
            AuditRow.after.not_like('%"user":%'),
        )
        found += [nameless, signs_in]
    return or_(*found)


Kind = Literal["orders", "safety", "people", "system"]


def _is_kind(kind: Kind) -> ColumnElement[bool]:
    """Every action is of one kind. One that no other kind has belongs to the app itself."""

    def starts(*groups: str) -> ColumnElement[bool]:
        return or_(*(AuditRow.action.startswith(f"{group}.") for group in groups))

    found = {
        "orders": starts("order", "draft"),
        "safety": starts("trading", "limits"),
        "people": or_(
            starts("user", "session", "invitation", "company"),
            AuditRow.action.in_((*_ABOUT_ONESELF, "account.refused", "account.sign_out")),
        ),
    }
    return found[kind] if kind != "system" else not_(or_(*found.values()))


async def read_page(
    sessions: Sessions,
    *,
    without: ColumnElement[bool] | None = None,
    before: int | None,
    limit: int,
    person: str = "",
    since: date | None = None,
    until: date | None = None,
    kind: Kind | None = None,
) -> tuple[list[AuditRow], int | None]:
    """Up to ``limit`` rows older than ``before``, newest first, and where the next page starts.
    Only those of the caller's organisation, and none that fits ``without``. The numbers have gaps
    where others have rows.

    ``since`` and ``until`` are days in India, both included.
    """
    query = select(AuditRow).order_by(AuditRow.seq.desc()).limit(limit + 1)
    if without is not None:
        query = query.where(not_(without))
    if before is not None:
        query = query.where(AuditRow.seq < before)
    if person.strip():
        query = query.where(_involves(person))
    if kind is not None:
        query = query.where(_is_kind(kind))
    if since is not None:
        query = query.where(AuditRow.at >= datetime.combine(since, time.min, IST))
    if until is not None:
        query = query.where(AuditRow.at <= datetime.combine(until, time.max, IST))
    async with sessions() as session:
        rows = list((await session.scalars(query)).all())
    return rows[:limit], rows[limit - 1].seq if len(rows) > limit else None


async def verify(sessions: Sessions) -> AuditCheck:
    """Walk the whole chain and report the first row that was changed, removed or added.

    The head is read first and only rows up to it are compared with it, so rows that other
    processes write in the meantime are not mistaken for damage. This reads the rows of every
    organisation, so it is for whoever runs the server.
    """
    with across("audit"):
        return await _verify(sessions)


async def _verify(sessions: Sessions) -> AuditCheck:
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
