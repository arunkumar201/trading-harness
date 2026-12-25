"""The paper run: how many trading days in a row had a clean check. docs/validation/paper-run.md

    python -m harness_api.paper_run report
    python -m harness_api.paper_run explain 2026-12-21 "why it differed, and what was fixed"

The record is the audit log: rows are only added, and each organisation reads its own. The worker
adds one for each check (``worker.jobs.paper_day``), and ``explain`` one for each explanation.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime

import orjson
from harness.calendar import IST, CalendarGap, SessionCalendar
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import Audit
from harness_api.context import FIRST_ORGANISATION, Caller, set_caller
from harness_api.db import AuditRow, create_engine, create_sessions
from harness_api.settings import Settings
from harness_api.trader_accounts import is_own

CHECKED = "paper_day.checked"
EXPLAINED = "paper_day.explained"
TARGET = 20


@dataclass(frozen=True, slots=True)
class Record:
    """One check of a day, or with ``explained`` the explanation of its differences."""

    day: date
    differences: int = 0
    code: Mapping[str, str] = field(default_factory=dict)
    sample: bool = False
    explained: bool = False
    fills: int = 0


@dataclass(frozen=True, slots=True)
class Count:
    clean: int = 0
    since: date | None = None
    restarted: tuple[date, str] | None = None
    """The newest day that started the count again, and why."""
    waits: date | None = None
    """Today, while it has no check and can still get one."""
    sample: bool = False
    """Some of the clean days were checked on made-up prices."""
    fills: int = 0
    """Checked on the clean days. None at all says that nothing was traded."""


def count(records: Sequence[Record], now: datetime, calendar: SessionCalendar) -> Count:
    """``records`` in the order they were written. Days run from the first check to the last
    session that can no longer get one."""
    checks: dict[date, list[Record]] = {}
    unexplained: dict[date, int] = {}
    for record in records:
        if record.explained:
            unexplained.pop(record.day, None)
            continue
        checks.setdefault(record.day, []).append(record)
        if record.differences:
            unexplained[record.day] = record.differences
    if not checks:
        return Count()

    today = now.astimezone(IST).date()
    waits = today if today not in checks and calendar.is_session(today) else None
    last = today if today in checks else calendar.previous_session(today)
    clean, since, restarted, sample, fills = 0, None, None, False, 0
    code: Mapping[str, str] | None = None
    for day in calendar.sessions(min(checks), last):
        made = checks.get(day, [])
        changed: set[str] = set()
        for record in made:
            if code is not None:
                both = code.keys() | record.code.keys()
                changed |= {name for name in both if code.get(name) != record.code.get(name)}
            code = record.code
        if not made:
            why = "no check was made"
        elif day in unexplained:
            why = f"unexplained differences: {unexplained[day]}"
        elif changed:
            why = f"the code of orders, risk or the ledger changed: {', '.join(sorted(changed))}"
        else:
            clean, since = clean + 1, since or day
            sample = sample or any(record.sample for record in made)
            fills += max(record.fills for record in made)  # a second run sees them again
            continue
        clean, since, restarted, sample, fills = 0, None, (day, why), False, 0
    return Count(clean, since, restarted, waits, sample, fills)


async def records(session: AsyncSession) -> tuple[str | None, list[Record]]:
    """The account of the newest check of the caller's organisation, and everything about it. The
    count is of the shared one: a trader's own begins on another day, and can end on any."""
    query = select(AuditRow).where(AuditRow.action.in_((CHECKED, EXPLAINED))).order_by(AuditRow.seq)
    rows = (await session.scalars(query)).all()
    checked = (row.target for row in reversed(rows) if row.action == CHECKED and row.target)
    account = next((target for target in checked if not is_own(target)), None)
    found = []
    for row in rows:
        if row.target != account or row.after is None:
            continue
        after = orjson.loads(row.after)
        day = date.fromisoformat(after["day"])
        if row.action == EXPLAINED:
            found.append(Record(day, explained=True))
        else:
            differences, code = after["difference_count"], after["code"]
            found.append(Record(day, differences, code, after["sample"], fills=after["fills"]))
    return account, found


def report(account: str | None, found: Count) -> str:
    if account is None:
        return f"No check has been made yet. Clean trading days in a row: 0 of {TARGET}"
    lines = [f"Paper account: {account}", f"Clean trading days in a row: {found.clean} of {TARGET}"]
    if found.since:
        lines.append(f"Since: {found.since}")
        lines.append(f"Fills checked in these days: {found.fills}")
    if found.restarted:
        day, why = found.restarted
        lines.append(f"Last restart: {day}, {why}")
    else:
        lines.append("Last restart: none")
    if found.waits:
        lines.append(f"The check of today, {found.waits}, is not made yet.")
    if found.sample:
        lines.append("Made-up sample prices were used: this is a rehearsal, not the paper run.")
    return "\n".join(lines)


async def main(arguments: Sequence[str], now: datetime | None = None) -> int:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--organisation", default=FIRST_ORGANISATION, help="its id")
    parser = argparse.ArgumentParser(prog="python -m harness_api.paper_run")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("report", parents=[shared])
    explain = commands.add_parser("explain", parents=[shared])
    explain.add_argument("day", type=date.fromisoformat)
    explain.add_argument("reason")
    asked = parser.parse_args(arguments)

    settings = Settings()
    engine = create_engine(settings.database_url.get_secret_value(), 1)
    try:
        set_caller(Caller(organisation_id=asked.organisation))
        async with create_sessions(engine).begin() as session:
            account, found = await records(session)
            if asked.command == "report":
                print(report(account, count(found, now or datetime.now(IST), SessionCalendar())))
                return 0
            if not any(r.day == asked.day and r.differences for r in found):
                print(f"No check of {asked.day} found a difference.", file=sys.stderr)
                return 2
            if not asked.reason.strip():
                print("Say why it differed.", file=sys.stderr)
                return 2
            await Audit(settings.code_version).add(
                session,
                EXPLAINED,
                target=account,
                after={"day": asked.day.isoformat()},
                reason=asked.reason.strip(),
            )
            print(f"The differences of {asked.day} are explained.")
            return 0
    except CalendarGap as gap:
        print(gap, file=sys.stderr)
        return 2
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
