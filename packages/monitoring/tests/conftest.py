from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, time
from pathlib import Path

import pytest

from harness_monitoring.calendar import SessionCalendar
from harness_monitoring.clock import IST, ManualClock
from harness_monitoring.db import Database

# Made-up test holiday: Friday 25 December 2026. Tests never rely on a real holiday list.
HOLIDAY = date(2026, 12, 25)


def ist(day: date, hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute, second), IST).astimezone(UTC)


@pytest.fixture
def calendar() -> SessionCalendar:
    return SessionCalendar(holidays=[HOLIDAY], covered_years=[2026, 2027])


@pytest.fixture
def clock() -> ManualClock:
    """Starts on Tuesday 22 December 2026 at 10:00 IST, in market hours."""
    return ManualClock(ist(date(2026, 12, 22), 10))


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "monitoring.db"


@pytest.fixture
def db(db_path: Path) -> Iterator[Database]:
    database = Database(db_path)
    yield database
    database.close()
