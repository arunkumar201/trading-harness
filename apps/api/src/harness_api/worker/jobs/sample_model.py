"""With sample prices, trains one model for each forecast, so a fresh install shows forecasts.

    sample_model:<spec>    once: train, register as shadow, and forecast the last session

The model is trained and checked like any other. It is a shadow model, so the app marks it as
experimental, and as sample data. Real prices never get a model this way.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from pathlib import Path

import structlog
from harness.calendar import sample_calendar
from harness.market import FIELDS, MarketDataProvider
from harness_prediction import (
    DEFAULT_SPECS,
    FileModelRegistry,
    ForecastSpec,
    MarketData,
    TrainSettings,
    recorded_train,
)
from harness_prediction.adapters import market_data_from_panel

from harness_api.backtests import ProviderFactory, Worker, loaded
from harness_api.forecasts import SERVING, Models, Stage
from harness_api.worker.jobs.forecast import NightlyForecasts
from harness_api.worker.queue import NewJob, utc_now
from harness_api.worker.runner import JobFunction, NotYet, Run

log = structlog.get_logger("harness_api.worker.jobs.sample_model")

SETTINGS = TrainSettings(min_train_sessions=200)  # the sample market has about three years
_SECONDS = 3600.0
_THREADS = 2
_BY = "the app"
_AT_ONCE = 2
"""Training takes minutes. The worker has more slots, so other jobs still get their turn."""
_WAIT = timedelta(minutes=1)


def sample_data(provider: MarketDataProvider) -> MarketData:
    """Every sample price there is."""
    panel = provider.panel([found.symbol for found in provider.instruments()])
    first, last = panel["close"].index[0].date(), provider.last_session()
    meta = provider.meta()
    return market_data_from_panel(
        {name: panel[name] for name in FIELDS},
        source=meta.source,
        synthetic=True,
        adjusted=True,
        # A month ahead, so that the next session is known.
        calendar=sample_calendar().sessions(first, last + timedelta(days=30)),
    )


def _train(folder: Path, spec: ForecastSpec, settings: TrainSettings, commit: str) -> str:
    """Runs in a process of its own, which can be stopped while it trains."""
    card = recorded_train(
        folder, spec, settings, lambda: sample_data(loaded()), commit=commit, threads=_THREADS
    )
    return card.model_id


class SampleModels:
    def __init__(
        self,
        models: Models,
        nightly: NightlyForecasts,
        factory: ProviderFactory,
        folder: Path,
        *,
        wanted: bool,
        settings: TrainSettings = SETTINGS,
        clock: Callable[[], datetime] = utc_now,
        commit: str = "",
    ) -> None:
        """``wanted`` is true only with sample prices."""
        self._models = models
        self._nightly = nightly
        self._factory = factory
        self._folder = folder
        self._wanted = wanted
        self._settings = settings
        self._clock = clock
        self._commit = commit
        self._training = 0

    def functions(self) -> Mapping[str, JobFunction]:
        return {"sample_model": self._run}

    def plan(self, now: datetime) -> list[NewJob]:
        if not self._wanted:
            return []
        return [
            NewJob(f"sample_model:{spec.key}", "sample_model", {"spec": spec.key})
            for spec in DEFAULT_SPECS
        ]

    async def _run(self, run: Run) -> None:
        spec = next(s for s in DEFAULT_SPECS if s.key == run.payload["spec"])
        serving = await self._models.list(SERVING)
        if any(found.is_sample and found.spec == spec.key for found in serving):
            await run.save({"skipped": "A sample model is in use already."})
            return
        if self._training >= _AT_ONCE:
            raise NotYet("Other sample models are being trained first.", _WAIT)
        self._training += 1
        worker = Worker(self._factory)
        try:
            model_id = await worker.run(
                _SECONDS, _train, self._folder, spec, self._settings, self._commit
            )
        finally:
            worker.stop()
            self._training -= 1
        files = FileModelRegistry(self._folder / "models")
        await self._models.add(files.card(model_id), files.digest(model_id), _BY)
        saved = await self._models.get(model_id)
        if saved is None or saved.stage == Stage.RETIRED:
            await run.save({"skipped": f"{model_id} was retired."})
            return
        if saved.stage == Stage.CANDIDATE:
            why = "A sample model for sample prices"
            await self._models.move(model_id, Stage.SHADOW, person=_BY, reason=why)
        day = self._nightly.last_session(self._clock())
        # Also after the next open: the record then marks the forecasts as late.
        counts = await self._nightly.make(day, model_id)
        log.info("sample_model_ready", model=model_id, day=day.isoformat())
        await run.save({"model": model_id, **counts})
