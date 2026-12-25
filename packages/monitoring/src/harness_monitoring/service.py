"""Puts the parts together. An app creates one ``MonitoringService`` and feeds it.

Threads and connections: quotes and events use one database connection and one lock. Sending,
scoring and API reads each have their own connection, so none of them can hold up a quote for
longer than one short write.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from contextlib import suppress
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path

from .alerts.engine import AlertEngine, QuoteResult
from .alerts.seen import SeenEvents
from .alerts.store import AlertStore, Firing
from .calendar import CalendarError, TradingCalendar
from .clock import Clock, SystemClock
from .db import STORAGE_ERRORS, Database, Role, Storage
from .forecasts.ledger import ForecastLedger, StoredForecast
from .forecasts.model_state import ModelWatch
from .forecasts.models import ForecastRecord, Outcome
from .forecasts.outcomes import EvaluationSummary, OutcomeEvaluator
from .forecasts.scorecard import ScorecardService
from .forecasts.thesis import ThesisChange, ThesisMonitor
from .notify.base import Channel
from .notify.dispatcher import Dispatcher
from .notify.inapp import IN_APP, InAppChannel
from .notify.outbox import Outbox
from .ops.audit import AuditLog
from .ops.health import (
    AuditChainCheck,
    CheckResult,
    DatabaseCheck,
    DeliveryBacklogCheck,
    HealthRegistry,
)
from .ops.metrics import Metrics
from .types import AccountDay, ForecastUpdate, MarketEvent, PriceHistory, Quote

logger = logging.getLogger(__name__)

_TICK_SECONDS = 1.0
_KEEP_INTRADAY_BARS = timedelta(days=60)


class MonitoringService:
    def __init__(
        self,
        storage: Path | str | Callable[[Role], Storage],
        calendar: TradingCalendar,
        history: PriceHistory,
        *,
        clock: Clock | None = None,
        channels: Sequence[Channel] = (),
        thesis_channels: Sequence[str] = (IN_APP,),
        model_channels: Sequence[str] = (IN_APP,),
        score_every: timedelta = timedelta(minutes=10),
        standby: bool = False,
        live_prices: bool = True,
    ) -> None:
        """``storage`` is the file to keep everything in, or what opens another one. On ``standby``
        it answers its tools, and checks nothing until ``take_over``. ``live_prices`` is False in an
        app that never calls ``on_quote``, so that their absence is no fault."""
        self.clock = clock or SystemClock()
        self.calendar = calendar
        self.metrics = Metrics()
        self._score_every = score_every
        self._retried_on: date | None = None
        self._judge_models = False
        self._thesis_channels = tuple(thesis_channels)

        opened = partial(_in_file, storage) if isinstance(storage, Path | str) else storage
        self._live_db = opened("live")
        self._send_db = opened("send")
        self._work_db = opened("work")
        self._api_db = opened("api")
        self._health_db = opened("health")

        # Live path.
        live_audit = AuditLog(self._live_db, self.clock)
        self._outbox = Outbox(self._live_db, self.clock)
        self.engine = AlertEngine(
            AlertStore(self._live_db, self.clock, live_audit),
            self._outbox,
            live_audit,
            calendar,
            self.clock,
            self.metrics,
            on_fired=self._wake,
            standby=standby,
        )
        self._live_ledger = ForecastLedger(
            self._live_db, calendar, self.clock, live_audit, self.metrics
        )
        self._thesis = ThesisMonitor(
            self._live_db,
            self._live_ledger,
            calendar,
            self.clock,
            live_audit,
            self.metrics,
            on_change=self._thesis_changed,
            share_ratio=history.share_ratio,
            standby=standby,
        )
        self._thesis_seen = -1 if standby else self._newest_forecast()
        self._thesis_day: date | None = None

        # Sending.
        self.inbox = InAppChannel(self._send_db, self.clock)
        self.channels: tuple[Channel, ...] = (self.inbox, *channels)
        self._dispatcher = Dispatcher(
            self._send_db,
            self.clock,
            self.channels,
            self.metrics,
            AuditLog(self._send_db, self.clock),
        )

        # Scoring.
        work_audit = AuditLog(self._work_db, self.clock)
        work_ledger = ForecastLedger(self._work_db, calendar, self.clock, work_audit, self.metrics)
        self._evaluator = OutcomeEvaluator(
            self._work_db, work_ledger, calendar, history, self.clock, self.metrics
        )
        self._model_watch = ModelWatch(
            self._work_db,
            ScorecardService(self._work_db, work_ledger),
            calendar,
            self.clock,
            work_audit,
            Outbox(self._work_db, self.clock),
            channels=model_channels,
        )

        # API and chat.
        self.audit = AuditLog(self._api_db, self.clock)
        self.alerts = AlertStore(self._api_db, self.clock, self.audit)
        self.seen = SeenEvents(self._work_db, self.clock)
        """For whoever calls ``on_event``: which events are new. Only the process that checks may
        say that one is done."""
        self.forecasts = ForecastLedger(
            self._api_db, calendar, self.clock, self.audit, self.metrics
        )
        self.scorecards = ScorecardService(self._api_db, self.forecasts)
        self.models = ModelWatch(
            self._api_db,
            self.scorecards,
            calendar,
            self.clock,
            self.audit,
            Outbox(self._api_db, self.clock),
            channels=model_channels,
        )
        """For reading a model's state, and for a person to allow a stopped model again."""
        self.theses = ThesisMonitor(
            self._api_db,
            self.forecasts,
            calendar,
            self.clock,
            self.audit,
            self.metrics,
            standby=True,
        )
        """For reading a thesis's status and history. The live one is separate."""

        self.health = HealthRegistry(self.clock)
        self.health.add(DatabaseCheck(self._health_db))
        self.health.add(AlertEngineCheck(self))
        if live_prices:
            self.health.add(PriceFeedCheck(self), critical=False)
        self.health.add(DeliveryBacklogCheck(self._health_db, self.clock), critical=False)
        self.health.add(
            AuditChainCheck(AuditLog(self._health_db, self.clock), self.clock), critical=False
        )

    def take_over(self) -> None:
        """Read again what the process that checked before this one saved. Call it on the thread
        that calls ``on_quote``, before the first quote."""
        self.engine.start_over()
        self._thesis.refresh()

    def stand_by(self) -> None:
        """The opposite: another process checks from now on. Call it after ``run`` has returned."""
        self.engine.stand_by()

    # --- live data. Call these from one thread.

    def on_quote(self, quote: Quote) -> QuoteResult:
        result = self.engine.on_quote(quote)
        if result.gate != "accepted":
            return result
        try:
            if self._thesis.on_quote(quote):
                self._wake()
        except STORAGE_ERRORS:
            # Nothing was saved, so the next quote tries again. The price feed must go on.
            self.metrics.storage_errors.inc()
            logger.exception("thesis_storage_error")
        return result

    def on_event(self, event: MarketEvent) -> tuple[Firing, ...]:
        """A database error is raised. Send the event again then: a repeat is harmless."""
        firings = self.engine.on_event(event)
        if self._thesis.on_event(event):
            self._wake()
        return firings

    def on_account(self, account: AccountDay) -> tuple[Firing, ...]:
        """The account's result so far today. Errors are raised: send it again."""
        return self.engine.on_account(account)

    def on_forecast(self, update: ForecastUpdate) -> tuple[Firing, ...]:
        """A new forecast, for ``forecast_change`` alerts. Errors are raised: send it again."""
        return self.engine.on_forecast(update)

    def tick(self) -> tuple[Firing, ...]:
        """Housekeeping, about once a second. ``run`` calls it."""
        fired = self.engine.tick()
        newest = self._newest_forecast()
        today = self.calendar.local_date(self.clock.now())
        if newest != self._thesis_seen or today != self._thesis_day:
            self._thesis.refresh()
            self._thesis_seen, self._thesis_day = newest, today
        return fired

    # --- forecasts

    def record_forecast(self, forecast: ForecastRecord, actor: str) -> StoredForecast:
        """Save a forecast before its outcome is known. The live thesis check picks it up."""
        return self.forecasts.record(forecast, actor)

    def score_forecasts(self) -> EvaluationSummary:
        """Compare every forecast whose horizon has ended with the real result, and judge the
        models on it.

        The first run of each day also retries the unresolved ones: a stock that was locked or
        suspended trades again, and leaving it out would flatter the scores.
        """
        today = self.calendar.local_date(self.clock.now())
        first_today = today != self._retried_on
        summary = self._evaluator.run(retry_unresolved=first_today)
        self._retried_on = today
        # A flag, so that a judging that fails after the results are saved is tried again.
        self._judge_models |= first_today or summary.scored > 0
        if self._judge_models:
            changes = self._model_watch.refresh()
            self._judge_models = False
            if changes:
                self._wake()
        return summary

    def latest_outcome(self, forecast_id: str) -> Outcome | None:
        return self._evaluator.latest(forecast_id)

    # --- lifecycle

    async def run(self, stop: asyncio.Event) -> None:
        """Run the background work until ``stop`` is set.

        Run it on the event loop that calls ``on_quote``, so that both use one thread.
        """
        sending = asyncio.create_task(self._dispatcher.run(stop))
        jobs = [
            asyncio.create_task(self._every(_TICK_SECONDS, stop, self._tick_job)),
            asyncio.create_task(
                self._every(self._score_every.total_seconds(), stop, self._score_job)
            ),
            asyncio.create_task(self._every(86_400, stop, self._prune_job)),
        ]
        await asyncio.gather(sending, *jobs)

    async def _every(
        self, seconds: float, stop: asyncio.Event, job: Callable[[], Awaitable[None]]
    ) -> None:
        while not stop.is_set():
            try:
                await job()
            except Exception:  # One bad round must not end the loop.
                logger.exception("monitoring_job_failed", extra={"job": job.__name__})
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), seconds)

    async def _tick_job(self) -> None:
        self.tick()

    async def _score_job(self) -> None:
        await asyncio.to_thread(self.score_forecasts)

    async def _prune_job(self) -> None:
        before = self.clock.now() - _KEEP_INTRADAY_BARS
        await asyncio.to_thread(self.alerts.prune_bars, before)

    def close(self) -> None:
        for db in (self._live_db, self._send_db, self._work_db, self._api_db, self._health_db):
            db.close()

    def _wake(self) -> None:
        self._dispatcher.wake()

    def _newest_forecast(self) -> int:
        row = self._live_db.one("SELECT MAX(seq) AS seq FROM forecasts")
        return 0 if row is None else row["seq"] or 0

    def _thesis_changed(self, change: ThesisChange) -> None:
        """Runs inside the change's transaction, so both are saved or neither."""
        symbol = change.instrument_id.partition(":")[2]
        broken = change.status == "broken"
        forecast = self._live_ledger.require(change.forecast_id).forecast
        ahead = f"{forecast.horizon_sessions} session" + "s" * (forecast.horizon_sessions != 1)
        self._outbox.enqueue(
            dedupe_key=f"thesis:{change.dedupe_key}",
            kind="thesis",
            title=f"{symbol}: the reason behind a forecast "
            + ("no longer holds" if broken else "got weaker"),
            body=f"A {forecast.direction.value} forecast over {ahead}. {change.reason}",
            severity="warning" if broken else "info",
            channels=self._thesis_channels,
            instrument_id=change.instrument_id,
            ref_id=change.forecast_id,
            is_sample=change.is_sample,
        )


def _in_file(path: Path | str, role: Role) -> Database:
    return Database(path, busy_timeout_ms=1_000) if role == "health" else Database(path)


class AlertEngineCheck:
    """Down while alerts can't be saved."""

    name = "alert_engine"

    def __init__(self, service: MonitoringService) -> None:
        self._service = service

    async def check(self) -> CheckResult:
        if self._service.engine.storage_ok:
            return CheckResult(status="ok")
        return CheckResult(status="down", detail="Alerts could not be saved at the last try.")


class PriceFeedCheck:
    """Says when alerts are quiet because prices stopped, and not because nothing happened."""

    name = "price_feed"
    MAX_QUIET = timedelta(seconds=60)

    def __init__(self, service: MonitoringService) -> None:
        self._service = service

    async def check(self) -> CheckResult:
        now = self._service.clock.now()
        calendar = self._service.calendar
        today = calendar.local_date(now)
        try:
            session = calendar.session(today)
        except CalendarError:
            session = None
        if not calendar.covers(today):
            return CheckResult(
                status="degraded",
                detail=f"No holiday list is loaded for {today.year}, so market days may be wrong.",
            )
        if session is None or not session.contains(now):
            return CheckResult(status="ok", detail="The market is closed.")
        if now - session.open < self.MAX_QUIET:
            return CheckResult(status="ok", detail="The market has just opened.")
        watched = self._service.engine.watched_instruments()
        quiet = [i for i in watched if self._is_quiet(i, now)]
        if not quiet:
            return CheckResult(status="ok", data={"watched": len(watched)})
        return CheckResult(
            status="down" if len(quiet) == len(watched) else "degraded",
            detail=f"No fresh price for {len(quiet)} of {len(watched)} watched instruments.",
            data={"watched": len(watched), "quiet": len(quiet), "examples": [*quiet[:5]]},
        )

    def _is_quiet(self, instrument_id: str, now: datetime) -> bool:
        gate = self._service.engine.gate
        # An app running on sample prices has no real feed to lose, only the sample one.
        last = gate.last_accepted(instrument_id) or gate.last_accepted(
            instrument_id, is_sample=True
        )
        return last is None or now - last > self.MAX_QUIET
