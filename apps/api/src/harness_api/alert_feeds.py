"""What the alerts look at besides prices: the paper account, the stored news and the forecasts.

``Alerts`` runs one of these loops for each organisation, as that organisation. So the account is
its own, and what fires stays in its own inbox. News and forecasts are the same for everyone.

It only reads, and only what an alert that is on waits for. The alert engine saves which news,
forecast or day an alert fired on, so what is read again after a restart raises nothing twice.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import orjson
import structlog
from harness.market import MarketDataProvider
from harness_market import InstrumentId
from harness_monitoring.service import MonitoringService
from harness_monitoring.types import AccountDay, ForecastUpdate, MarketEvent
from sqlalchemy import select

from harness_api.db import ForecastRow, Sessions, WorldEventImpactRow, WorldEventRow
from harness_api.forecast_reader import ForecastReader
from harness_api.paper import PaperService

log = structlog.get_logger("harness_api.alert_feeds")

_LOOK_SECONDS = 5.0
# After a restart. The engine drops news that is older.
_NEWS_BACK = timedelta(hours=6)
# Forecasts come once a session, so this also covers a long weekend.
_FORECASTS_BACK = timedelta(days=4)
_SEVERITY = {"low": 0.3, "medium": 0.6, "high": 1.0}


class AlertFeeds:
    def __init__(
        self,
        sessions: Sessions,
        paper: Callable[[], PaperService],
        provider: MarketDataProvider,
        *,
        news: bool,
    ) -> None:
        """``paper`` gives the account of the caller's organisation. ``news`` is whether this
        installation collects any."""
        self._sessions = sessions
        self._paper = paper
        self._forecasts = ForecastReader(sessions, provider)
        self._sample = provider.synthetic
        # No second source confirms a story yet.
        self.missing = {"verified_event": "confirmed news"} | ({} if news else {"event": "news"})
        """What alerts get no data for, see ``MonitoringTools``."""

    async def run(self, service: MonitoringService) -> None:
        """Until it is cancelled. A round that fails is tried again."""
        looks = _Looks(service, self._sessions, self._paper, self._forecasts, self._sample)
        while True:
            for look in (looks.account, looks.news, looks.forecasts):
                await _try(look)
            await asyncio.sleep(_LOOK_SECONDS)


async def _try(look: Callable[[], Awaitable[None]]) -> None:
    try:
        await look()
    except Exception:  # the database or the prices may be away
        log.exception("alert_look_failed", look=look.__name__)


class _Looks:
    """The rounds for one organisation. What was seen is only kept to do less work."""

    def __init__(
        self,
        service: MonitoringService,
        sessions: Sessions,
        paper: Callable[[], PaperService],
        forecasts: ForecastReader,
        sample: bool,
    ) -> None:
        self._service = service
        self._sessions = sessions
        self._paper = paper
        self._reader = forecasts
        self._sample = sample
        self._seen_news: dict[str, datetime] = {}
        self._seen_forecasts: dict[str, datetime] = {}

    def _shift(self) -> timedelta:
        """From the real time to the time of the alerts, which on sample prices is another one."""
        return self._service.clock.now() - datetime.now(UTC)

    # --- the account

    async def account(self) -> None:
        if not self._service.engine.active("daily_loss"):
            return
        risk = await self._paper().peek()
        if risk is None:
            return
        loss = next(use for use in risk.limits if use.name == "max_daily_loss")
        self._service.on_account(
            AccountDay(
                session=risk.as_of,
                loss=loss.used or Decimal(0),
                max_daily_loss=loss.limit,
                as_of=self._service.clock.now(),
                is_sample=risk.synthetic,
            )
        )

    # --- news

    async def news(self) -> None:
        if not self._service.engine.active("event"):
            return
        since = datetime.now(UTC) - _NEWS_BACK
        self._seen_news = {i: at for i, at in self._seen_news.items() if at >= since}
        async with self._sessions() as session:
            # Only linked ones: before that, nobody knows which stocks a story is about.
            ids = await session.execute(
                select(WorldEventRow.id, WorldEventRow.linked_at)
                .where(WorldEventRow.linked_at >= since)
                .order_by(WorldEventRow.linked_at, WorldEventRow.id)
            )
            new = {i: at for i, at in ids if at is not None and i not in self._seen_news}
            if not new:
                return
            rows = await session.scalars(
                select(WorldEventRow)
                .where(WorldEventRow.id.in_(new))
                .order_by(WorldEventRow.linked_at, WorldEventRow.id)
            )
            links = await session.execute(
                select(WorldEventImpactRow.event_id, WorldEventImpactRow.symbol)
                .where(WorldEventImpactRow.event_id.in_(new))
                .distinct()
                .order_by(WorldEventImpactRow.symbol)
            )
            events = list(rows)
            stocks: defaultdict[str, list[str]] = defaultdict(list)
            for event_id, symbol in links:
                stocks[event_id].append(str(InstrumentId.of(symbol)))
        self._service.engine.refresh()  # an alert made just now waits for these too
        shift = self._shift()
        for row in events:
            self._service.on_event(
                MarketEvent(
                    event_id=row.id,
                    kind=row.category,
                    headline=row.title,
                    source=row.source,
                    occurred_at=row.listed_at + shift,
                    received_at=new[row.id] + shift,
                    instruments=tuple(stocks[row.id]),
                    tags=frozenset({row.country} if row.country else ()),
                    severity=_SEVERITY.get(row.severity, 0),
                    is_sample=self._sample,
                )
            )
            self._seen_news[row.id] = new[row.id]  # after it: an error sends the story again

    # --- forecasts

    async def forecasts(self) -> None:
        rules = self._service.engine.active("forecast_change")
        wanted = {rule.instrument_id for rule in rules if rule.instrument_id is not None}
        if not wanted:
            return
        since = datetime.now(UTC) - _FORECASTS_BACK
        self._seen_forecasts = {i: at for i, at in self._seen_forecasts.items() if at >= since}
        async with self._sessions() as session:
            rows = await session.scalars(
                select(ForecastRow)
                .where(
                    ForecastRow.instrument_id.in_(wanted),
                    ForecastRow.recorded_at >= since,
                    ForecastRow.is_sample == self._sample,
                    ForecastRow.decision != "none",
                )
                .order_by(ForecastRow.seq)
            )
            new = [row for row in rows if row.id not in self._seen_forecasts]
        if new:
            self._service.engine.refresh()
        for row in new:
            for update in await self._update(row):
                self._service.on_forecast(update)
            self._seen_forecasts[row.id] = row.recorded_at

    async def _update(self, row: ForecastRow) -> Iterable[ForecastUpdate]:
        """Nothing for a model whose forecast the app doesn't show, and for a first forecast."""
        horizon = orjson.loads(row.payload)["spec"]["horizon"]
        symbol = row.instrument_id.partition(":")[2]
        shown = (await self._reader.stock(symbol, horizon)).forecasts
        if row.id not in {forecast.id for forecast in shown}:
            return ()
        async with self._sessions() as session:
            before = await session.scalar(
                select(ForecastRow.payload)
                .where(
                    ForecastRow.instrument_id == row.instrument_id,
                    ForecastRow.model_version == row.model_version,
                    ForecastRow.horizon == horizon,
                    ForecastRow.base_day < row.base_day,
                    ForecastRow.decision != "none",
                )
                .order_by(ForecastRow.base_day.desc())
                .limit(1)
            )
        if before is None:
            return ()
        return (
            ForecastUpdate(
                instrument_id=row.instrument_id,
                session=row.base_day,
                horizon_sessions=horizon,
                probability=orjson.loads(row.payload)["prob_positive"],
                previous=orjson.loads(before)["prob_positive"],
                model_version=row.model_version,
                received_at=row.recorded_at + self._shift(),
                is_sample=row.is_sample,
            ),
        )
