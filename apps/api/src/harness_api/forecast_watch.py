"""Hands each saved forecast to the alerts, which watch it until its last day.

From then on the monitoring package checks every live price against it, and writes a message in the
app once the price has moved so far the other way that the reason behind the forecast no longer
holds. Forecasts are the same for everyone, and each organisation gets its own messages.

It only copies. ``forecasts`` stays the one record, and a copy that is there already is left alone.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

import orjson
import structlog
from harness_monitoring.calendar import CalendarError
from harness_monitoring.forecasts.ledger import ForecastConflictError, ForecastRejectedError
from harness_monitoring.predictions import forecast_from_prediction
from harness_monitoring.service import MonitoringService
from sqlalchemy import func, select

from harness_api.alerts import AlertsByOrganisation
from harness_api.db import ForecastRow, Sessions
from harness_api.forecast_reader import is_watched

log = structlog.get_logger("harness_api.forecast_watch")

_LOOK_SECONDS = 30.0
_ACTOR = "forecast-job"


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
            (organisation, service)
            for organisation, service in self._alerts.services()
            if self._done.get(organisation, 0) < newest
        ]
        if not behind:
            return
        rows = await self._open(newest)
        for organisation, service in behind:
            if await asyncio.to_thread(_record, service, rows):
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
