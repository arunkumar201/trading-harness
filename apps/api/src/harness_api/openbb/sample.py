"""Made-up macro series for an app that runs on made-up prices without OpenBB. None is stored."""

from __future__ import annotations

import math
from collections.abc import Collection, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

from harness_api.openbb.client import Point
from harness_api.openbb.series import SERIES, Series
from harness_api.openbb.store import Stored

SOURCE = "Sample macro series"
DETAIL = (
    "Made-up sample figures. For real ones run scripts/openbb.sh, fill in OPENBB_URL and restart."
)
_YEARS = 5
_LEVEL = {
    "%": (4.0, 0.03),
    "US$ a barrel": (72.0, 0.9),
    "US$ per MMBtu": (3.0, 0.05),
    "\u20b9": (86.0, 0.12),
    "index": (120.0, 0.4),
}


def sample_series(groups: Collection[str]) -> list[Series]:
    """With the ids of the real ones, so that the rules still link them to stocks."""
    return [
        replace(one, title=f"Sample: {one.title}", owner="Made up")
        for one in SERIES.values()
        if one.group in groups
    ]


def _points(series: Series, today: date) -> list[Point]:
    """The same wave on every run, so that nobody takes it for a market."""
    base, step = _LEVEL[series.unit]
    shift = sum(map(ord, series.id))
    points = []
    for back in range(_YEARS * 365, 0, -1):
        day = today - timedelta(days=back)
        if day.day != 1 if series.every == "month" else day.weekday() >= 5:
            continue
        at = day.toordinal() + shift
        value = base + step * (math.sin(at / 9) * 6 + math.sin(at / 41) * 10)
        points.append(Point(day, round(value, 2)))
    return points


class SampleStore:
    """Reads like ``MacroStore``."""

    async def read(self, series_id: str, start: date | None = None) -> Stored:
        return (await self.read_many([series_id], start))[series_id]

    async def read_many(
        self, series_ids: Collection[str], start: date | None = None
    ) -> dict[str, Stored]:
        today = datetime.now(UTC).date()
        return {
            name: Stored(_from(_points(SERIES[name], today), start), None, 0) for name in series_ids
        }


def _from(points: Sequence[Point], start: date | None) -> list[Point]:
    return [point for point in points if start is None or point.day >= start]


__all__ = ["DETAIL", "SOURCE", "SampleStore", "sample_series"]
