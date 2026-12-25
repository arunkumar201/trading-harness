"""Saves the leads of one session now, for when the evening job could not.

    python -m harness_api.worker.leads 2026-12-21

It does what the job does, but doesn't wait for announcements. A list that was saved stays as it is,
and after the next session has opened none is saved any more.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
from datetime import date

from harness.calendar import CalendarGap

from harness_api.services import Overrides, build_services
from harness_api.settings import Settings
from harness_api.worker.jobs.leads import daily_leads
from harness_api.worker.runner import Failed, NotYet


async def save(settings: Settings, day: date, *, overrides: Overrides | None = None) -> str:
    """Returns what to tell the person."""
    given = overrides or Overrides(warm_up=False)
    services = await build_services(settings, given, trading=False)
    try:
        done = await daily_leads(services, given.clock).make(day)
    finally:
        await services.close()
    if done["status"] != "saved":
        return f"The list of {day} was saved before. It stays as it is."
    kind = "sample leads" if services.provider.synthetic else "leads"
    return f"The list of {day} is saved, with {done['leads']} {kind}."


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Saves the leads of one session now.")
    parser.add_argument("day", type=date.fromisoformat, help="such as 2026-12-21")
    asked = parser.parse_args(argv)
    try:
        print(asyncio.run(save(Settings(), asked.day)))
    except (CalendarGap, Failed, NotYet) as error:
        print(error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
