"""Makes the forecasts of each session, in the evening, before the next one opens.

    forecast_day:2026-12-21        from 18:30 IST: queues one job for each model in use
    forecast:2026-12-21:<model>    that model's forecasts for every stock

The input is saved before the rows, so every row can be made again:
``python -m harness_api.worker.models rebuild <forecast-id>``. A session that could not be done
before the next open is left out. A forecast made later would know part of its result.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pandas as pd
import structlog
from harness.calendar import IST, SessionCalendar, sample_calendar
from harness.market import FIELDS, MarketDataProvider
from harness_market.session import EXTRA_HOLIDAYS, SPECIAL
from harness_prediction import FileModelRegistry, MarketData, RankingPolicy, answer
from harness_prediction.adapters import market_data_from_panel
from harness_prediction.features import FEATURES
from harness_prediction.inputs import InputStore
from harness_prediction.ranking import failed_limits
from harness_prediction.universe import most_traded

from harness_api.audit import Audit
from harness_api.db import Sessions
from harness_api.forecasts import SERVING, ForecastRecord, Judged, Models, Stage, next_open
from harness_api.training.settings import read_moves
from harness_api.worker.queue import JobQueue, NewJob, utc_now
from harness_api.worker.runner import JobFunction, NotYet, Run, in_thread

log = structlog.get_logger("harness_api.worker.jobs.forecast")

_START = time(18, 30)
"""The exchanges publish the day's files at about 18:00."""
_LOOK_AGAIN = timedelta(minutes=15)
_TRADED_LATELY = 10
"""Sessions. A stock without a trade for longer is left out, as if it had left the market."""


@dataclass(frozen=True, slots=True)
class Prices:
    calendar: SessionCalendar
    until: Callable[[date], MarketData | None]
    """All prices up to a session, or None when that session's are not there yet. Blocks."""
    most_traded: Callable[[date, int], MarketData | None] | None = None
    """The same for a model that was trained on this many of the most traded stocks."""


def every_symbol(provider: MarketDataProvider) -> list[str]:
    """Also the stocks that left, from a source that kept them."""
    kept: Callable[[], list[str]] | None = getattr(provider, "every_symbol", None)
    return kept() if kept else [found.symbol for found in provider.instruments()]


def trading_days(calendar: SessionCalendar, index: pd.Index, until: date) -> list[date]:
    """From the first price to ``until``, with the special sessions that there are prices for."""
    priced = {day.date() for day in pd.DatetimeIndex(index)}
    unpriced = {day for day in SPECIAL if day <= max(priced)} - priced
    return [day for day in calendar.sessions(min(priced), until) if day not in unpriced]


def provider_prices(
    provider: MarketDataProvider,
    real_moves: Callable[[], Iterable[str]] = tuple,
) -> Prices:
    """The prices that the app shows. ``MARKET_PROVIDER`` says which."""
    calendar = sample_calendar() if provider.synthetic else SessionCalendar(EXTRA_HOLIDAYS)
    # Enough sessions for the longest feature. Fewer prices make a smaller input to keep.
    history = timedelta(days=round(max(spec.lookback for spec in FEATURES.values()) * 1.6) + 30)

    def until(day: date) -> MarketData | None:
        if provider.last_session() < day:
            return None
        symbols = [found.symbol for found in provider.instruments()]
        panel = provider.panel(symbols, day - history, day)
        lately = panel["close"].tail(_TRADED_LATELY).notna().any()
        shown = lately.index[lately]
        meta = provider.meta()
        return market_data_from_panel(
            {name: panel[name][shown] for name in FIELDS},
            source=meta.source,
            synthetic=meta.synthetic,
            adjusted=meta.adjusted,
            # Up to the next session, so that the forecast knows when it opens.
            calendar=trading_days(calendar, panel["close"].index, calendar.next_session(day)),
        )

    def chosen(day: date, most: int) -> MarketData | None:
        if provider.last_session() < day:
            return None
        panel = provider.panel(every_symbol(provider), day - history, day)
        meta = provider.meta()
        return most_traded(
            panel,
            most,
            source=meta.source,
            synthetic=meta.synthetic,
            adjusted=meta.adjusted,
            calendar=trading_days(calendar, panel["close"].index, calendar.next_session(day)),
            real_moves=read_moves(real_moves()),
        )

    return Prices(calendar, until, chosen)


class NightlyForecasts:
    def __init__(
        self,
        queue: JobQueue,
        sessions: Sessions,
        audit: Audit,
        folder: Path,
        prices: Prices,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._queue = queue
        self._models = Models(sessions, audit)
        self._record = ForecastRecord(sessions, prices.calendar, clock=clock)
        self._artifacts = FileModelRegistry(folder / "models")
        self._inputs = InputStore(folder / "inputs")
        self._prices = prices
        self._clock = clock

    def functions(self) -> Mapping[str, JobFunction]:
        return {"forecast_day": self._day, "forecast": self._model}

    def last_session(self, now: datetime) -> date:
        return self._prices.calendar.last_completed_session(now)

    async def make(self, day: date, model_id: str) -> dict[str, int]:
        """Judge every stock with one model and put the answers on record."""
        model = await self._models.get(model_id)
        if model is None or model.stage not in SERVING:
            return {"saved": 0}
        data = await in_thread(self._read, day, model_id)
        if data is None:
            raise NotYet(f"The prices of {day} are not there yet.", _LOOK_AGAIN)
        judged = await in_thread(self._judge, data, day, model_id, model.artifact_hash)
        saved = await self._record.save(judged, Stage(model.stage))
        counts = {name: 0 for name in ("accepted", "rejected", "none")}
        for item in judged:
            counts[item.decision] += 1
        log.info("forecasts_saved", day=day.isoformat(), model=model_id, rows=saved, **counts)
        return {"saved": saved, **counts}

    def plan(self, now: datetime) -> list[NewJob]:
        """The last session, until the next one opens."""
        day = self._prices.calendar.last_completed_session(now)
        start = datetime.combine(day, _START, IST)
        return [NewJob(f"forecast_day:{day}", "forecast_day", {"day": day.isoformat()}, start)]

    async def _day(self, run: Run) -> None:
        day = run.payload["day"]
        models = await self._models.list(SERVING)
        for model in models:
            what = {"day": day, "model": model.id}
            await self._queue.add(NewJob(f"forecast:{day}:{model.id}", "forecast", what))
        await run.save({"models": len(models)})

    async def _model(self, run: Run) -> None:
        day, model_id = date.fromisoformat(run.payload["day"]), run.payload["model"]
        if await self._record.has(model_id, day):
            return  # an earlier run saved them all, and died before it could say so
        model = await self._models.get(model_id)
        if model is None or model.stage not in SERVING:
            await run.save({"skipped": "The model is not in use any more."})
            return
        if self._clock() >= next_open(self._prices.calendar, day):
            log.warning("forecast_missed", day=day.isoformat(), model=model_id)
            await run.save({"skipped": "The next session has opened."})
            return
        await run.save(await self.make(day, model_id))

    def _read(self, day: date, model_id: str) -> MarketData | None:
        most = self._artifacts.card(model_id).settings.get("most_stocks")
        if most is None or self._prices.most_traded is None:
            return self._prices.until(day)
        return self._prices.most_traded(day, most)

    def _judge(
        self, data: MarketData, day: date, model_id: str, artifact_hash: str
    ) -> list[Judged]:
        if self._artifacts.digest(model_id) != artifact_hash:
            raise ValueError(f"The files of {model_id} are not the ones that were registered.")
        known = data.truncated(day)
        self._inputs.save(known)
        found = answer(known, model_id, self._artifacts, as_of=day, now=self._clock)
        card = self._artifacts.card(model_id)
        policy = RankingPolicy.model_validate(card.settings.get("policy", {}))
        reasons = failed_limits(found.forecasts, card.spec, policy)
        return [
            *(Judged(said, why) for said, why in zip(found.forecasts, reasons, strict=True)),
            *(Judged(said) for said in found.refused),
        ]
