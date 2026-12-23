"""Makes forecasts from the sample prices, and puts each one on record before its outcome is known.

``packages/prediction`` trains, checks and forecasts. ``packages/monitoring`` keeps the record and
scores it. The first training takes minutes, so it runs in a process of its own. After that, each
close takes a second.

Real prices get no forecasts yet: they need a list of the stocks that left the exchange.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path

import structlog
from harness.calendar import SessionCalendar
from harness.market import MarketDataProvider
from harness.tools import Health
from harness_monitoring.predictions import forecast_from_prediction
from harness_monitoring.service import MonitoringService
from harness_prediction import (
    DEFAULT_SPECS,
    DataKind,
    FileModelRegistry,
    ForecastSpec,
    MarketData,
    ReproductionError,
    SqliteForecastStore,
    TrainSettings,
    forecast,
    train,
)
from harness_prediction.adapters import market_data_from_panel
from harness_prediction.connector import PredictionConnector

from harness_api.backtests import ProviderFactory, Worker, loaded

log = structlog.get_logger("harness_api.forecasts")

SETTINGS = TrainSettings(min_train_sessions=200)  # as in the demo of packages/prediction
_THREADS = 2
_TRAIN_SECONDS = 3600.0
_CHECK_SECONDS = 60.0
_RETRY_SECONDS = 3600.0
# A sample model never passes its release checks, so the ranking leaves out every stock.
_LEFT_OUT = "model_not_approved"

# --- inside the worker process ------------------------------------------------------------------


def _open(folder: Path) -> tuple[SqliteForecastStore, FileModelRegistry]:
    folder.mkdir(parents=True, exist_ok=True)
    return SqliteForecastStore(folder / "forecasts.sqlite"), FileModelRegistry(folder / "models")


def _sample_data() -> MarketData:
    provider = loaded()
    panel = provider.panel([i.symbol for i in provider.instruments()])
    first, last = panel["close"].index[0].date(), provider.last_session()
    # A month ahead, so that the next session is known.
    days = SessionCalendar(assume_weekdays=True).sessions(first, last + timedelta(days=30))
    return market_data_from_panel(
        panel, source=provider.meta().source, synthetic=True, adjusted=True, calendar=days
    )


def _train(folder: Path, spec: ForecastSpec, settings: TrainSettings) -> str:
    store, registry = _open(folder)
    store.close()
    return train(_sample_data(), spec, settings, registry, threads=_THREADS).model_id


def _forecast(folder: Path, spec: ForecastSpec, now: datetime) -> bool:
    """Forecast the newest session. False when there is no model for it, or only an old one."""
    store, registry = _open(folder)
    with store:
        cards = registry.list(horizon=spec.horizon, data_kind=DataKind.SAMPLE)
        card = next((c for c in cards if c.spec == spec), None)
        if card is None:
            return False
        data = _sample_data()
        # The test trained a new model for each block of sessions, so they hold no longer than one.
        block = TrainSettings.model_validate(card.settings).test_sessions
        if sum(day.date() > card.label_end for day in data.sessions) > block:
            return False
        try:
            made = forecast(data, card.model_id, registry, threads=_THREADS, now=lambda: now)
        except ReproductionError:  # the forecast code changed since
            return False
        store.save(made)
        return True


# --- in the server ------------------------------------------------------------------------------


class _Connector(PredictionConnector):
    """Also says why there are no forecasts, or no new ones."""

    note: tuple[Health, str] | None = None

    async def status(self) -> tuple[Health, str]:
        return self.note or await super().status()


class Forecasts:
    def __init__(
        self,
        folder: Path,
        provider: MarketDataProvider,
        *,
        specs: Sequence[ForecastSpec] = DEFAULT_SPECS,
        settings: TrainSettings = SETTINGS,
    ) -> None:
        self._folder = folder
        self._provider = provider
        self._specs = specs
        self._settings = settings
        self._store, registry = _open(folder)
        kind = DataKind.SAMPLE if provider.synthetic else DataKind.REAL
        self.connector = _Connector(self._store, registry, data_kind=kind)
        if not provider.synthetic:
            self.connector.note = (
                Health.NOT_CONFIGURED,
                "Forecasts are made from sample prices only for now, so there are none here.",
            )

    async def keep_making(
        self, factory: ProviderFactory, record: MonitoringService, now: Callable[[], datetime]
    ) -> None:
        """Forecast each session once it has closed. ``record`` scores them when the time comes."""
        done: date | None = None
        while True:
            wait = _CHECK_SECONDS
            try:
                newest = await asyncio.to_thread(self._provider.last_session)
                if newest != done:
                    await self.make(newest, factory, record, now)
                    done = newest
            except Exception:
                log.exception("forecasts_failed")
                self.connector.note = (
                    Health.DEGRADED,
                    "The last try to make sample forecasts failed. The API's log says why.",
                )
                wait = _RETRY_SECONDS
            await asyncio.sleep(wait)

    async def make(
        self,
        session: date,
        factory: ProviderFactory,
        record: MonitoringService,
        now: Callable[[], datetime],
    ) -> None:
        worker = Worker(factory)
        try:
            for spec in self._specs:
                if await asyncio.to_thread(self._saved, session, spec):
                    continue
                if not await worker.run(_TRAIN_SECONDS, _forecast, self._folder, spec, now()):
                    self.connector.note = (
                        Health.DEGRADED,
                        "Sample forecasts are being made. The first ones take a few minutes.",
                    )
                    model = await worker.run(
                        _TRAIN_SECONDS, _train, self._folder, spec, self._settings
                    )
                    log.info("forecast_model_trained", model_id=model)
                    if not await worker.run(_TRAIN_SECONDS, _forecast, self._folder, spec, now()):
                        raise RuntimeError(f"the new model {model} can't be used")
                # At once: the record marks a forecast that comes late.
                await asyncio.to_thread(self._put_on_record, session, spec, record)
        finally:
            worker.stop()
        # Again for all, in case the app stopped between the two steps above.
        for spec in self._specs:
            await asyncio.to_thread(self._put_on_record, session, spec, record)
        self.connector.note = None
        log.info("forecasts_ready", session=session.isoformat())

    def close(self) -> None:
        self._store.close()

    def _saved(self, session: date, spec: ForecastSpec) -> bool:
        return bool(self._store.session(session, spec.horizon, data_kind=DataKind.SAMPLE))

    def _put_on_record(self, session: date, spec: ForecastSpec, record: MonitoringService) -> None:
        for made in self._store.session(session, spec.horizon, data_kind=DataKind.SAMPLE):
            # One made after the next open is no forecast of it, so it never counts.
            if made.is_backfill or record.forecasts.get(made.forecast_id) is not None:
                continue
            record.record_forecast(
                forecast_from_prediction(
                    made.model_dump(mode="json"), record.calendar, rejection_reason=_LEFT_OUT
                ),
                actor="prediction",
            )
