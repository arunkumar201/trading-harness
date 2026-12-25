"""Made-up rupees for one dollar, for running with no keys. Always marked as sample data."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from harness_market.exchange_rates.rates import Rate
from harness_market.session import IST


def sample_rates(start: date, end: date) -> list[Rate]:
    """One rate for each weekday from ``start`` to ``end``. A day's rate never changes."""
    days = (start + timedelta(days=n) for n in range((end - start).days + 1))
    return [_rate(day) for day in days if day.weekday() < 5]


def _rate(day: date) -> Rate:
    as_of = datetime.combine(day, time(13), IST).astimezone(UTC)
    # Up and down between 85.00 and 86.20, two paise a day.
    value = Decimal("85.00") + Decimal("0.02") * abs(day.toordinal() % 120 - 60)
    known_at = as_of + timedelta(minutes=30)
    return Rate("USD", "INR", value, "sample", as_of, known_at, synthetic=True)
