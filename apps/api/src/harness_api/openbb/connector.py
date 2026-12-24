"""The running integration: its health, its two chat tools and the settings behind them."""

from __future__ import annotations

import time
from collections.abc import Collection, Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from harness.tools import Health, Tool, ToolError, ToolInput, ToolResult
from pydantic import Field

from harness_api.openbb.client import NoAnswer, OpenBBClient, OpenBBError
from harness_api.openbb.job import KIND
from harness_api.openbb.sample import DETAIL, SampleStore, sample_series
from harness_api.openbb.sample import SOURCE as SAMPLE_SOURCE
from harness_api.openbb.series import SERIES, Series
from harness_api.openbb.store import MacroStore, Stored
from harness_api.worker.queue import JobQueue

SOURCE = "FRED, through OpenBB"
_ASK_AGAIN = 300.0
_OLD = {"day": timedelta(days=10), "month": timedelta(days=100)}
"""FRED gets daily figures up to a week late, and monthly ones weeks after the month."""
_SPARK = 30


def chosen_series(groups: Collection[str]) -> list[Series]:
    return [series for series in SERIES.values() if series.group in groups]


def summary_of(series: Series, stored: Stored, today: date) -> dict[str, Any]:
    points = stored.points
    last = points[-1] if points else None
    return {
        "id": series.id,
        "title": series.title,
        "group": series.group,
        "unit": series.unit,
        "every": series.every,
        "owner": series.owner,
        "day": last.day if last else None,
        "value": last.value if last else None,
        "previous": points[-2].value if len(points) > 1 else None,
        "recent": [point.value for point in points[-_SPARK:]],
        "known_at": stored.known_at,
        "old": last is not None and today - last.day > _OLD[series.every],
    }


class ListInput(ToolInput):
    pass


class SeriesInput(ToolInput):
    series_id: str = Field(max_length=40, description="An id from list_macro_series.")
    days: int = Field(default=365, ge=7, le=3650)


class MacroConnector:
    name = "openbb"
    title = "OpenBB macro data"

    def __init__(
        self,
        client: OpenBBClient | None,
        store: MacroStore | SampleStore,
        queue: JobQueue,
        groups: Collection[str],
        *,
        chat: bool,
    ) -> None:
        """Without a ``client`` it shows the made-up sample."""
        self.client = client
        self._store = store
        self._queue = queue
        chosen = chosen_series(groups) if client else sample_series(groups)
        self._series = {series.id: series for series in chosen}
        self._chat = chat
        self._answered = False
        self._said: tuple[float, tuple[Health, str]] | None = None

    def tools(self) -> Iterable[Tool]:
        if not self._chat:
            return []
        return [
            Tool(
                name="list_macro_series",
                description="World and India macro series that are stored here, with the newest "
                "value of each: US rates, oil, gas, the rupee and inflation.",
                input_model=ListInput,
                handler=self._list,
            ),
            Tool(
                name="get_macro_series",
                description="The past values of one macro series. For background: when each value "
                "was published is not known, so don't backtest with it.",
                input_model=SeriesInput,
                handler=self._one,
            ),
        ]

    async def status(self) -> tuple[Health, str]:
        if self.client is None:
            return Health.DEGRADED, DETAIL
        now = time.monotonic()
        if self._said is None or now - self._said[0] > _ASK_AGAIN or self._said[1][0] != Health.OK:
            self._said = (now, await self._ask(self.client))
        health, detail = self._said[1]
        if health is Health.OK and (problem := await self._collected()):
            return Health.DEGRADED, problem
        return health, detail

    async def _collected(self) -> str | None:
        """What the newest collection could not read. The service answers without a FRED key too."""
        found = await self._queue.newest([KIND], 1)
        failed = found[0].progress.get("failed") if found else None
        if not failed:
            return None
        return f"{len(failed)} series could not be read last time. {failed[0]}"

    async def _ask(self, client: OpenBBClient) -> tuple[Health, str]:
        try:
            await client.verify()
        except NoAnswer as error:
            # One that never answered is still to be set up. One that did has gone away.
            return (Health.DOWN if self._answered else Health.NOT_CONFIGURED), str(error)
        except OpenBBError as error:
            return Health.DOWN, str(error)
        self._answered = True
        return Health.OK, "Connected to OpenBB 5 or later."

    async def close(self) -> None:
        if self.client is not None:
            await self.client.close()

    async def _list(self, args: ListInput) -> ToolResult:
        stored = await self._store.read_many(list(self._series))
        today = datetime.now(UTC).date()
        rows = [summary_of(one, stored[one.id], today) for one in self._series.values()]
        for row in rows:
            del row["recent"]
            row["day"], row["known_at"] = _text(row["day"]), _text(row["known_at"])
        return ToolResult(
            summary=f"{len(rows)} macro series.",
            data={"series": rows},
            source=SOURCE if self.client else SAMPLE_SOURCE,
            synthetic=self.client is None,
            as_of=max((row["day"] for row in rows if row["day"]), default=None),
        )

    async def _one(self, args: SeriesInput) -> ToolResult:
        series = self._series.get(args.series_id.upper())
        if series is None:
            raise ToolError(f"There is no macro series {args.series_id}. See list_macro_series.")
        since = datetime.now(UTC).date() - timedelta(days=args.days)
        points = (await self._store.read(series.id, since)).points
        if not points:
            raise ToolError(f"No value of {series.title} is stored for those days yet.")
        return ToolResult(
            summary=f"{series.title}: {points[-1].value:g} {series.unit} on {points[-1].day}, "
            f"after {points[0].value:g} on {points[0].day}.",
            data={
                "id": series.id,
                "unit": series.unit,
                "points": [{"date": str(point.day), "value": point.value} for point in points],
            },
            source=f"{series.owner}, by {SOURCE}" if self.client else SAMPLE_SOURCE,
            synthetic=self.client is None,
            as_of=str(points[-1].day),
        )


def _text(value: date | datetime | None) -> str | None:
    return None if value is None else value.isoformat()


__all__ = ["SOURCE", "MacroConnector", "chosen_series", "summary_of"]
