"""The daily check of each organisation's paper account against its trades: when, and what it found.

The worker makes it (``worker.jobs.account_check``). Its report is the ``progress`` of a job that
belongs to the organisation, so nobody else can read it. The status page shows the newest one.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from harness.calendar import IST, SessionCalendar
from sqlalchemy import select

from harness_api.db import JobRow, Sessions
from harness_api.schemas import StatusPart
from harness_api.worker.queue import JobStatus

KIND = "account_check"
_FROM = time(16, 0)
"""IST, half an hour after the close, so that the day's last trades are in."""
_LATE_AFTER = timedelta(hours=2)
_CALENDAR = SessionCalendar(assume_weekdays=True)  # a year without a holiday list is checked too


def session_to_check(now: datetime) -> tuple[date, datetime]:
    """The last trading day that has ended, and when its check starts."""
    day = _CALENDAR.last_completed_session(now)
    return day, datetime.combine(day, _FROM, IST)


async def status_part(sessions: Sessions, now: datetime) -> StatusPart:
    """The newest check of the caller's organisation, in words for a customer."""
    ended = (JobStatus.DONE, JobStatus.FAILED)
    async with sessions() as session:
        row = await session.scalar(
            select(JobRow)
            .where(JobRow.kind == KIND, JobRow.status.in_(ended))
            .order_by(JobRow.id.desc())  # the id starts with the day
            .limit(1)
        )
    if row is None:
        return _part("off", "No check yet. A worker makes one after each trading day.")
    day, report = date.fromisoformat(row.payload["day"]), row.progress
    the_check = f"The check of {day.day} {day:%B}"
    if "ok" not in report:
        return _part("limited", f"{the_check} could not be finished, so nobody knows yet.")
    if not report["ok"]:
        first, count = report["differences"][0], report["difference_count"]
        return _part(
            "down",
            f"{the_check} found {count} {'difference' if count == 1 else 'differences'} that the "
            f"trades don't explain. The first: {first['field']} in {first['store']} should be "
            f"{first['expected']}, but is {first['stored']}.",
        )
    expected, _ = session_to_check(now - _LATE_AFTER)
    if day < expected:
        return _part(
            "limited",
            f"The check of {expected.day} {expected:%B} is missing. {the_check} found no "
            "difference.",
        )
    return _part("ok", f"{the_check} found that the account fits its trades.")


def _part(state: str, detail: str) -> StatusPart:
    return StatusPart.model_validate(
        {"key": KIND, "title": "Daily account check", "state": state, "detail": detail}
    )
