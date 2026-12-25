"""What the status page says about the daily check of the caller's paper account.

The worker makes the check (``worker.jobs.paper_day``). Its report is the ``progress`` of a job that
belongs to the organisation, so nobody else can read it. The status page shows the newest one.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from harness.calendar import SessionCalendar
from sqlalchemy import select

from harness_api.db import JobRow, Sessions
from harness_api.schemas import StatusPart
from harness_api.worker.queue import JobStatus

KIND = "paper_day"
_LATE_AFTER = timedelta(hours=4)
"""After the close. The exchanges publish the day's prices at about 18:00."""
_CALENDAR = SessionCalendar(assume_weekdays=True)  # only to say that a check is missing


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
        found = f"{count} difference" if count == 1 else f"{count} differences"
        return _part(
            "down",
            f"{the_check} found {found}. The first: {first['field']} in {first['store']} "
            f"should be {first['expected']}, but is {first['stored']}.",
        )
    expected = _CALENDAR.last_completed_session(now - _LATE_AFTER)
    if day < expected:
        return _part(
            "limited",
            f"The check of {expected.day} {expected:%B} is missing. {the_check} found no "
            "difference.",
        )
    return _part("ok", f"{the_check} found that the account fits its trades.")


def _part(state: str, detail: str) -> StatusPart:
    return StatusPart.model_validate(
        {"key": "account_check", "title": "Daily account check", "state": state, "detail": detail}
    )
