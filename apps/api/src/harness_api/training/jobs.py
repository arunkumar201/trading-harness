"""The jobs that make and move models. Only the worker may write to the models table.

    train_model:<id>             trains one candidate in a process of its own, with limits
    train_model:<month>:<spec>   the same by the clock, when an admin asked for that
    model_stage:<id>             what an admin decided: on trial, in use or retired

Nothing here promotes a model by itself, and an unproven one can't be: see ``Models.move``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine, Mapping
from concurrent.futures.process import BrokenProcessPool
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import structlog
from harness.calendar import IST, SessionCalendar
from harness.market import MarketDataProvider
from harness.tools import ToolError
from harness_market.session import EXTRA_HOLIDAYS
from harness_prediction import (
    DEFAULT_SPECS,
    FileModelRegistry,
    ForecastSpec,
    MarketData,
    TrainSettings,
    recorded_train,
)
from harness_prediction.registry import RegistryError
from harness_prediction.universe import most_traded

from harness_api.backtests import ProviderFactory, Worker, loaded
from harness_api.context import acting_as, caller
from harness_api.forecasts import SERVING, Models, RegistryRefusal, Stage
from harness_api.training.settings import MLFLOW, QLIB, LightGbmIntegration, read_moves
from harness_api.worker.jobs.backtest import limit_memory
from harness_api.worker.jobs.forecast import every_symbol, trading_days
from harness_api.worker.jobs.sample_model import SETTINGS as SAMPLE
from harness_api.worker.jobs.sample_model import sample_data
from harness_api.worker.queue import JobQueue, NewJob
from harness_api.worker.runner import Failed, JobFunction, NotYet, Run, in_thread

log = structlog.get_logger("harness_api.training")

TRAIN = "train_model"
STAGE = "model_stage"
SYNC = "mlflow_sync"
SPECS = {spec.key: spec for spec in DEFAULT_SPECS}
WHO_ASKED = ("kind", "user", "session", "trace_id")
"""Of the caller, for the audit log."""
_THREADS = 2
_LOOK_AGAIN = timedelta(seconds=15)
_SCHEDULE = "the schedule"


@dataclass(frozen=True, slots=True)
class Asked:
    """What the training process needs to know."""

    spec: ForecastSpec
    settings: TrainSettings
    years: int
    memory_mb: int
    real_moves: tuple[str, ...]
    commit: str = ""


def _as_who_asked(run: Run) -> AbstractContextManager[None]:
    """For the audit log. A training of the schedule has nobody who asked."""
    who = run.payload.get("caller")
    if who is None:
        return nullcontext()
    return acting_as(replace(caller(), **{field: who[field] for field in WHO_ASKED}))


def first_day(calendar: SessionCalendar, last: date, years: int) -> date:
    """As far back as asked for, but not into a year without a holiday list."""
    year = last.year
    while calendar.covers(year - 1):
        year -= 1
    return max(date(year, 1, 1), last - timedelta(days=round(365.25 * years)))


def training_data(provider: MarketDataProvider, asked: Asked) -> MarketData:
    """Sample prices as they are, and real ones with the stocks that have left."""
    last = provider.last_session()
    if provider.synthetic:
        return sample_data(provider)
    meta = provider.meta()
    calendar = SessionCalendar(EXTRA_HOLIDAYS)
    panel = provider.panel(every_symbol(provider), first_day(calendar, last, asked.years), last)
    return most_traded(
        panel,
        asked.settings.most_stocks or len(panel["close"].columns),
        source=meta.source,
        synthetic=False,
        adjusted=meta.adjusted,
        calendar=trading_days(calendar, panel["close"].index, last),
        real_moves=read_moves(asked.real_moves),
    )


def _fit(folder: Path, asked: Asked) -> str:
    """Runs in a process of its own, which can be stopped while it trains. The run is written
    down under ``folder``: see ``harness-prediction report``."""
    limit_memory(asked.memory_mb)
    card = recorded_train(
        folder,
        asked.spec,
        asked.settings,
        lambda: training_data(loaded(), asked),
        commit=asked.commit,
        years=asked.years,
        threads=_THREADS,
    )
    return card.model_id


class ModelJobs:
    def __init__(
        self,
        queue: JobQueue,
        models: Models,
        factory: ProviderFactory,
        folder: Path,
        settings: Callable[[], LightGbmIntegration],
        last_session: Callable[[], date],
        *,
        sample: bool,
        is_on: Callable[[str], bool] = lambda integration: False,
        real: TrainSettings | None = None,
        made_up: TrainSettings = SAMPLE,
        commit: str = "",
    ) -> None:
        """``sample`` says what kind of prices the app has. ``real`` and ``made_up`` are how a
        model is trained and tested on each."""
        self._queue = queue
        self._models = models
        self._factory = factory
        self._folder = folder
        self._settings = settings
        self._last_session = last_session
        self._sample = sample
        self._is_on = is_on
        self._real = real or TrainSettings()
        self._made_up = made_up
        self._commit = commit

    def functions(self) -> Mapping[str, JobFunction]:
        return {TRAIN: self._train, STAGE: self._stage}

    def plan(self, now: datetime) -> list[NewJob]:
        """New candidates each month. Never with sample prices, which don't change."""
        if self._sample or self._settings().retrain != "monthly":
            return []
        month = now.astimezone(IST).strftime("%Y-%m")
        return [
            NewJob(f"{TRAIN}:{month}:{key}", TRAIN, {"spec": key, "by": _SCHEDULE}) for key in SPECS
        ]

    def _asked(self, run: Run) -> Asked:
        chosen = self._settings()
        features = {"features": run.payload.get("features", "core")}
        universe = {} if self._sample else {"most_stocks": chosen.most_stocks}
        base = self._made_up if self._sample else self._real
        return Asked(
            spec=SPECS[run.payload["spec"]],
            settings=TrainSettings.model_validate(base.model_dump() | features | universe),
            years=chosen.years,
            memory_mb=chosen.memory_mb,
            real_moves=tuple(chosen.real_moves),
            commit=self._commit,
        )

    async def _train(self, run: Run) -> None:
        asked, hours = self._asked(run), self._settings().hours
        challenger = asked.settings.features != "core"
        if challenger and not self._is_on(QLIB):  # as a job of an integration that is off waits
            raise NotYet("It waits until the Qlib Alpha158 inputs are on.", _LOOK_AGAIN)
        worker = Worker(self._factory)
        try:
            fitting = worker.run(hours * 3600, _fit, self._folder, asked)
            model_id = await (self._while_qlib(fitting) if challenger else fitting)
        except TimeoutError:
            raise Failed(f"The training took longer than {hours:g} hours.") from None
        except (BrokenProcessPool, MemoryError):
            raise Failed(
                "The training's process ended early. It probably needed more than "
                f"{asked.memory_mb} MB of memory."
            ) from None
        except Failed:
            raise
        except (ToolError, ValueError) as error:  # the prices don't allow it, and the text says why
            raise Failed(f"{str(error)[:1].upper()}{str(error)[1:]}") from None
        except Exception as error:  # another try would end the same way, hours later
            log.exception("training_failed", key=run.key)
            why = f"The training failed because of a problem on our side ({type(error).__name__})."
            raise Failed(why) from error
        finally:
            worker.stop()
        files = FileModelRegistry(self._folder / "models")
        card = await in_thread(files.card, model_id)
        digest = await in_thread(files.digest, model_id)
        with _as_who_asked(run):
            new = await self._models.add(card, digest, run.payload["by"])
        failed = sum(not check.passed for check in card.checks)
        log.info("model_trained", model=model_id, new=new, failed_checks=failed)
        await run.save({"model": model_id, "new": new, "failed_checks": failed})
        if self._is_on(MLFLOW):
            await self._queue.add(NewJob(f"{SYNC}:{model_id}", SYNC))

    async def _while_qlib(self, fitting: Coroutine[Any, Any, str]) -> str:
        """The queue stops a training when LightGBM is turned off, but knows nothing of Qlib."""
        task = asyncio.ensure_future(fitting)
        try:
            while not (await asyncio.wait({task}, timeout=1))[0]:
                if not self._is_on(QLIB):
                    raise Failed("The Qlib Alpha158 inputs were turned off.")
            return task.result()
        finally:
            task.cancel()

    async def _stage(self, run: Run) -> None:
        model_id, stage = run.payload["model"], Stage(run.payload["stage"])
        model = await self._models.get(model_id)
        if model is None:
            raise Failed(f"No model {model_id} is registered.")
        if model.stage == stage:  # an earlier run did it, and died before it could say so
            return
        try:
            if stage in SERVING:
                digest = await in_thread(
                    FileModelRegistry(self._folder / "models").digest, model_id
                )
                if digest != model.artifact_hash:
                    raise Failed(f"The files of {model_id} are not the ones that were registered.")
            with _as_who_asked(run):
                await self._models.move(
                    model_id, stage, person=run.payload["by"], reason=run.payload["reason"]
                )
        except (RegistryError, RegistryRefusal) as error:
            raise Failed(str(error)) from None
        if stage in SERVING:
            # Its first forecasts now, if the next session hasn't opened yet, and not tomorrow.
            day = self._last_session()
            what = {"day": day.isoformat(), "model": model_id}
            await self._queue.add(NewJob(f"forecast:{day}:{model_id}", "forecast", what))


__all__ = ["SPECS", "STAGE", "SYNC", "TRAIN", "WHO_ASKED", "Asked", "ModelJobs", "training_data"]
