"""Runs the alerts of ``packages/monitoring`` inside the API, on the prices of the live analysis.

They run in the API and not in ``worker``, because there is one API and any number of workers, and
the in-app inbox belongs in the process that serves the browser. A lock beside the database file
makes sure of it: with a second process on the same file, one checks and sends, and the other
answers its tools and waits.
"""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

import structlog
from harness.calendar import SessionCalendar
from harness.market import MarketDataProvider
from harness.paper import utc_now
from harness.tools import Health
from harness_market import Flag
from harness_market import Quote as LiveQuote
from harness_monitoring.clock import SystemClock
from harness_monitoring.harness_bridge import HarnessCalendar, MonitoringConnector, ProviderHistory
from harness_monitoring.notify.base import Channel
from harness_monitoring.notify.email import EmailChannel
from harness_monitoring.notify.settings import NotifySettings
from harness_monitoring.notify.telegram import TelegramChannel
from harness_monitoring.notify.webhook import WebhookChannel
from harness_monitoring.service import MonitoringService
from harness_monitoring.types import Quote

from harness_api.context import caller
from harness_api.live import Feed

log = structlog.get_logger("harness_api.alerts")

_RETRY_SECONDS = 5.0
_STOP_SECONDS = 10.0

_NOT_FED = {"event": "news", "daily_loss": "results of the paper account"}
_FROM_PRICES = ("price_level", "percent_move", "volume_jump", "indicator", "stale_feed")


class _NoPrices(MonitoringConnector):
    """The web app reads this status, and then keeps price alerts itself, on each day's close."""

    async def status(self) -> tuple[Health, str]:
        return Health.NOT_CONFIGURED, "No live prices, so price alerts are kept in your browser."


class FeedClock:
    """A clock from a function. The feed's differs from the real time only for sample prices."""

    def __init__(self, read: Callable[[], datetime]) -> None:
        self._read = read

    def now(self) -> datetime:
        return self._read().astimezone(UTC)


class Alerts:
    def __init__(self, path: Path, service: MonitoringService, prices: Feed | None) -> None:
        self.service = service
        not_fed = dict(_NOT_FED)
        if prices is None:
            not_fed |= dict.fromkeys(_FROM_PRICES, "live prices")
        # An alert that can never fire is refused, so that nobody relies on it.
        kind = MonitoringConnector if prices is not None else _NoPrices
        self.connector = kind(service, actor=lambda: caller().actor, not_fed=not_fed)
        self._prices = prices
        self._lock_path = path.with_name(path.name + ".lock")
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def close(self) -> None:
        self._stop.set()
        if self._task is not None:
            await asyncio.wait({self._task}, timeout=_STOP_SECONDS)
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        self.service.close()

    async def _run(self) -> None:
        with self._lock_path.open("w") as lock:  # closing it gives the lock back
            if not await self._only_one(lock):
                return
            feed = asyncio.create_task(self._feed(self._prices)) if self._prices else None
            try:
                await self.service.run(self._stop)
            except Exception:
                log.exception("alerts_failed")
            finally:
                if feed is not None:
                    feed.cancel()
                    await asyncio.gather(feed, return_exceptions=True)

    async def _only_one(self, lock: TextIO) -> bool:
        """Wait until no other process runs these alerts. False when asked to stop first."""
        told = False
        while not self._stop.is_set():
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if not told:
                    log.warning("alerts_run_elsewhere", lock=str(self._lock_path))
                    told = True
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._stop.wait(), _RETRY_SECONDS)
            else:
                return True
        return False

    async def _feed(self, prices: Feed) -> None:
        try:
            listening = prices.hub.subscribe(bars=False)
            while True:
                _, _, quotes, _ = await listening.take()
                for quote in quotes:
                    self.service.on_quote(to_quote(quote))
        except Exception:  # the health of the alerts then says that no price comes
            log.exception("alert_feed_failed")


def to_quote(quote: LiveQuote) -> Quote:
    return Quote(
        instrument_id=str(quote.instrument),
        price=quote.price,
        exchange_ts=quote.exchange_ts,
        received_ts=quote.received_ts,
        source=quote.source,
        day_volume=quote.day_volume,
        prev_close=quote.prev_close,
        is_sample=Flag.SYNTHETIC in quote.flags,
    )


def _channels(settings: NotifySettings) -> tuple[Channel, ...]:
    """Web push is left out: it has no sender yet. The inbox is always there."""
    for name, missing in settings.describe_missing().items():
        if getattr(settings, name).enabled and missing:
            log.warning("notify_channel_off", channel=name, missing=missing)
    return (
        TelegramChannel(settings.telegram),
        EmailChannel(settings.email),
        # The real time, also on sample prices: a receiver refuses a signature with an old one.
        WebhookChannel(settings.webhook, SystemClock()),
    )


def open_alerts(
    path: Path,
    provider: MarketDataProvider,
    prices: Feed | None,
    notify: NotifySettings,
    now: Callable[[], datetime] = utc_now,
) -> Alerts:
    """``now`` is the real time. Forecasts keep to it, because daily closes do."""
    path.parent.mkdir(parents=True, exist_ok=True)
    service = MonitoringService(
        path,
        HarnessCalendar(SessionCalendar()),
        ProviderHistory(provider),
        clock=FeedClock(prices.clock) if prices is not None else None,
        forecast_clock=FeedClock(now),
        channels=_channels(notify),
    )
    return Alerts(path, service, prices)
