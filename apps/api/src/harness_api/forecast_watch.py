"""Hands each saved forecast to the alerts, which watch it until its last day.

From then on the monitoring package checks every live price against it, and writes a message in the
app once the price has moved so far the other way that the reason behind the forecast no longer
holds. Forecasts are the same for everyone, and each organisation gets its own messages.

It only copies. ``forecasts`` stays the one record, and a copy that is there already is left alone.

It also hands each new forecast, beside the one before it, to the ``forecast_change`` alerts.
The one before is read from ``forecasts``, and it is saved for each organisation which new ones its
alerts already had, so both hold after a restart. Only the process whose turn it is looks, see
``alert_storage``: any other has no rules, and would let a change pass.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from functools import partial
from typing import Any

import orjson
import structlog
from harness_monitoring.calendar import CalendarError
from harness_monitoring.forecasts.ledger import ForecastConflictError, ForecastRejectedError
from harness_monitoring.predictions import forecast_from_prediction
from harness_monitoring.service import MonitoringService
from harness_monitoring.types import ForecastUpdate
from sqlalchemy import func, select

from harness_api.alerts import Alerts, AlertsByOrganisation, NotOurTurn
from harness_api.db import ForecastRow, Sessions
from harness_api.forecast_reader import is_in_use, is_watched

log = structlog.get_logger("harness_api.forecast_watch")

_LOOK_SECONDS = 30.0
_ACTOR = "forecast-job"
_BACK = timedelta(days=14)
"""How far back the forecast before is looked for. One that is older is no news to compare with."""


class ForecastWatch:
    def __init__(
        self,
        sessions: Sessions,
        alerts: AlertsByOrganisation,
        *,
        synthetic: bool,
        every_seconds: float = _LOOK_SECONDS,
    ) -> None:
        self._sessions = sessions
        self._alerts = alerts
        self._synthetic = synthetic
        self._every = every_seconds
        self._done: dict[str, int] = {}
        """The newest row that each organisation has all forecasts up to."""

    async def run(self) -> None:
        while True:
            try:
                await self.look()
            except Exception:  # the database may be away; the next round tries again
                log.exception("forecast_watch_failed")
            await asyncio.sleep(self._every)

    async def look(self) -> None:
        async with self._sessions() as session:
            newest = await session.scalar(select(func.max(ForecastRow.seq))) or 0
        behind = [
            (organisation, alerts)
            for organisation, alerts in self._alerts.checked_here()
            if self._done.get(organisation, 0) < newest
        ]
        if not behind:
            return
        rows = await self._open(newest)
        changes = await self._changes(newest)
        for organisation, alerts in behind:
            try:
                whole = await asyncio.to_thread(_record, alerts.service, rows)
                await _tell(alerts, changes)
            except NotOurTurn:  # whose turn it is now looks too
                log.info("forecast_watch_left", organisation=organisation)
                continue
            except Exception:  # one broken storage must not cost the others their forecasts
                log.exception("forecast_watch_failed", organisation=organisation)
                continue
            if whole:
                self._done[organisation] = newest

    async def _open(self, newest: int) -> Sequence[ForecastRow]:
        """Those whose last day may still come. The ledger itself refuses one that is over."""
        async with self._sessions() as session:
            last = select(func.max(ForecastRow.base_day)).where(
                ForecastRow.is_sample == self._synthetic
            )
            day = await session.scalar(last)
            if day is None:
                return []
            found = await session.scalars(
                select(ForecastRow)
                .where(
                    ForecastRow.seq <= newest,
                    ForecastRow.is_sample == self._synthetic,
                    ForecastRow.decision == "accepted",
                    ForecastRow.target_day >= day - timedelta(days=1),
                )
                .order_by(ForecastRow.seq)
            )
            return [row for row in found if is_watched(row)]

    async def _changes(self, newest: int) -> Mapping[str, ForecastUpdate]:
        """For each stock and horizon, the newest forecast that the app shows beside the one before
        it, by the id of the newest. One that a limit left out shows too."""
        sample = ForecastRow.is_sample == self._synthetic
        async with self._sessions() as session:
            day = await session.scalar(select(func.max(ForecastRow.base_day)).where(sample))
            if day is None:
                return {}
            found = await session.scalars(
                select(ForecastRow)
                .where(
                    ForecastRow.seq <= newest,
                    sample,
                    ForecastRow.decision != "none",
                    ForecastRow.base_day >= day - _BACK,
                )
                .order_by(ForecastRow.seq)
            )
            rows = [row for row in found if is_in_use(row)]
        return await asyncio.to_thread(_compare, rows)


def _compare(rows: Sequence[ForecastRow]) -> Mapping[str, ForecastUpdate]:
    """``rows`` are oldest first."""
    shown: defaultdict[tuple[str, int | None], dict[date, ForecastRow]] = defaultdict(dict)
    for row in rows:
        days = shown[row.instrument_id, row.horizon]
        kept = days.get(row.base_day)
        # As the app picks: a model in use before one on trial, then the later answer.
        if kept is None or (row.stage == "active") >= (kept.stage == "active"):
            days[row.base_day] = row
    changes = {}
    for days in shown.values():
        if len(days) < 2:
            continue
        before, after = (days[day] for day in sorted(days)[-2:])
        old, new = orjson.loads(before.payload), orjson.loads(after.payload)
        changes[after.id] = ForecastUpdate(
            instrument_id=after.instrument_id,
            session=after.base_day,
            horizon_sessions=new["spec"]["horizon"],
            probability=new["prob_positive"],
            previous=old["prob_positive"],
            # The direction, as the track record has it (``forecast_from_prediction``).
            rises=new["expected_return"] >= 0,
            previous_rises=old["expected_return"] >= 0,
            model_version=after.model_version,
            previous_model_version=before.model_version,
            made_at=after.recorded_at,
            is_sample=after.is_sample,
        )
    return changes


async def _tell(alerts: Alerts, changes: Mapping[str, ForecastUpdate]) -> None:
    """Give the alerts those that are new to them. At the first look at them, all are old."""
    service = alerts.service
    new = await asyncio.to_thread(service.seen.new, "forecasts", changes.keys())
    await alerts.judge(service.tick)  # sees an alert that was made a moment ago
    done: list[str] = []
    try:
        for id_, change in changes.items():
            if id_ in new:
                # One at a time, so that prices come in between.
                await alerts.judge(partial(service.on_forecast, change))
                done.append(id_)
    finally:
        await asyncio.to_thread(service.seen.handled, "forecasts", done)


def _record(service: MonitoringService, rows: Sequence[ForecastRow]) -> bool:
    """False when one has to wait. Sample prices can run on a clock that is behind the real one."""
    whole, now = True, service.clock.now()
    for row in rows:
        if row.made_at > now:
            whole = False
            continue
        said: dict[str, Any] = orjson.loads(row.payload)
        try:
            forecast = forecast_from_prediction(said, service.calendar, rejection_reason=None)
            service.record_forecast(forecast, _ACTOR)
        except (ForecastRejectedError, ForecastConflictError, CalendarError, ValueError) as error:
            log.info("forecast_not_watched", forecast=row.id, reason=str(error))
    return whole
