"""Runs the alerts of ``packages/monitoring`` inside the API, on the prices of the live analysis.

They run in the API and not in ``worker``, because there is one API and any number of workers, and
the in-app inbox belongs in the process that serves the browser. A lock beside the database file
makes sure of it: with a second process on the same file, one checks and sends, and the other
answers its tools and waits.

With real daily prices and no live ones, the job ``worker/jobs/daily_alerts.py`` checks them on each
day's close. It writes what fired to the same file, and this process sends it.

Company announcements, news and the day's loss come from ``alert_events``.

Each organisation has a file and a service of its own (``AlertsByOrganisation``), so a rule, a
firing or a message can't reach another one. Where its messages go is its own too
(``alert_targets``).
"""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

import structlog
from harness.calendar import SessionCalendar
from harness.market import MarketDataProvider
from harness.tools import Health, Tool, ToolResult
from harness_market import Flag
from harness_market import Quality as PriceQuality
from harness_market import Quote as LiveQuote
from harness_monitoring.clock import SystemClock
from harness_monitoring.harness_bridge import HarnessCalendar, MonitoringConnector, ProviderHistory
from harness_monitoring.notify.base import Channel, ChannelError, Notification
from harness_monitoring.notify.email import EmailChannel
from harness_monitoring.notify.settings import NotifySettings
from harness_monitoring.notify.telegram import TelegramChannel
from harness_monitoring.notify.webhook import WebhookChannel
from harness_monitoring.service import MonitoringService
from harness_monitoring.types import Quote
from sqlalchemy.exc import SQLAlchemyError

from harness_api.alert_targets import NAMES, AlertTargets, SwitchedChannel
from harness_api.context import FIRST_ORGANISATION, Caller, acting_as, caller
from harness_api.live import Feed
from harness_api.tenancy import current_organisation

log = structlog.get_logger("harness_api.alerts")

_RETRY_SECONDS = 5.0
_LOOK_SECONDS = 5.0
_STOP_SECONDS = 10.0

_NO_FORECASTS = frozenset(
    ("list_forecasts", "get_forecast", "get_forecast_scorecard", "list_model_states")
)
"""Left out: the app keeps its forecasts in the database (``get_stock_forecast``), not in this file,
so these would tell the chat that there are none."""
_FROM_LIVE_PRICES = ("indicator", "stale_feed")
_FROM_PRICES = ("price_level", "percent_move", "volume_jump", *_FROM_LIVE_PRICES)


class _NoPrices(MonitoringConnector):
    """The web app reads this status, and then keeps price alerts itself, on each day's close."""

    async def status(self) -> tuple[Health, str]:
        return Health.NOT_CONFIGURED, "No live prices, so price alerts are kept in your browser."


class _DayCloses(MonitoringConnector):
    async def status(self) -> tuple[Health, str]:
        health, detail = await super().status()
        if health is Health.OK:
            detail = (
                "Price and volume alerts are checked once, after each day's prices load."
                " Announcements, news and the day's loss are looked at all day."
            )
        return health, detail


class _Off:
    """In place of a channel that nobody set up."""

    name = "off"
    enabled = False

    async def send(self, notification: Notification) -> None:
        raise ChannelError("it is off", retryable=False)


_OFF = _Off()


class FeedClock:
    """The time for the price feed. It differs from the real time only for sample prices."""

    def __init__(self, read: Callable[[], datetime]) -> None:
        self._read = read

    def now(self) -> datetime:
        return self._read().astimezone(UTC)


class Alerts:
    def __init__(
        self,
        path: Path,
        service: MonitoringService,
        prices: Feed | None,
        channels: Iterable[SwitchedChannel] = (),
        settings: Iterable[Channel] = (),
        *,
        closes: bool = False,
    ) -> None:
        """``settings`` are the channels of the server's settings. One that the organisation set up
        itself takes its place. ``closes`` says that the worker checks them on each day's close."""
        self.service = service
        self._channels = tuple(channels)
        self._settings = {channel.name: channel for channel in settings}
        self._targets: object = None
        not_fed: dict[str, str] = {}
        kind = MonitoringConnector
        if prices is None:
            not_fed = dict.fromkeys(_FROM_LIVE_PRICES if closes else _FROM_PRICES, "live prices")
            kind = _DayCloses if closes else _NoPrices
        # An alert that can never fire is refused, so that nobody relies on it.
        self.connector = kind(
            service, actor=lambda: caller().actor, not_fed=not_fed, closes_only=closes
        )
        self.tools = {
            tool.name: tool for tool in self.connector.tools() if tool.name not in _NO_FORECASTS
        }
        self._prices = prices
        self._lock_path = path.with_name(path.name + ".lock")
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    async def active(self) -> int:
        """How many alerts are on."""
        return len(await asyncio.to_thread(self.service.alerts.active_revisions))

    async def aim(self, targets: AlertTargets) -> None:
        """Send to what the caller's organisation set up now."""
        version = await targets.version()
        if version == self._targets:
            return
        own = await targets.channels()
        for channel in self._channels:
            channel.inner = own.get(channel.name) or self._settings.get(channel.name) or _OFF
        self._targets = version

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
                    # The alert checks can't see the quality, so a doubtful price stops here.
                    if quote.quality not in (PriceQuality.STALE, PriceQuality.SUSPECT):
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


def outside_channels(settings: NotifySettings) -> tuple[Channel, ...]:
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
) -> Alerts:
    path.parent.mkdir(parents=True, exist_ok=True)
    from_settings = outside_channels(notify)
    channels = tuple(SwitchedChannel(name) for name in NAMES)
    service = MonitoringService(
        path,
        HarnessCalendar(SessionCalendar(assume_weekdays=provider.synthetic)),
        ProviderHistory(provider),
        clock=FeedClock(prices.clock) if prices is not None else None,
        channels=channels,
        # Which models are in use is decided for the whole app. A customer can't stop one.
        model_channels=(),
        live_prices=prices is not None,
    )
    closes = checked_on_closes(provider, prices)
    return Alerts(path, service, prices, channels, from_settings, closes=closes)


def checked_on_closes(provider: MarketDataProvider, prices: object | None) -> bool:
    """Whether the worker checks the alerts, on each day's real close. ``prices`` are live ones."""
    return prices is None and not provider.synthetic


class AlertsByOrganisation:
    """The alerts of each organisation, in a file and a service of its own.

    The first one's stay in the file that was there. It also sends to the e-mail, Telegram and
    webhook of the settings, which are the platform's. The others send where they say themselves.
    """

    name = "monitoring"

    def __init__(
        self,
        first: Alerts,
        make: Callable[[str], Alerts],
        organisations: Callable[[], Awaitable[Iterable[str]]],
        targets: AlertTargets,
        *,
        look_every: float = _LOOK_SECONDS,
    ) -> None:
        """``organisations`` gives the ids of those that are not suspended."""
        self.first = first
        self.title = first.connector.title
        self._make = make
        self._organisations = organisations
        self._targets = targets
        self._look_every = look_every
        self._others: dict[str, Alerts] = {}
        self._opening = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None

    async def ours(self) -> Alerts:
        """Those of the caller's organisation, and never another one's."""
        organisation = current_organisation()
        if organisation == FIRST_ORGANISATION:
            return self.first
        if organisation in self._others:
            return self._others[organisation]
        async with self._opening:
            if organisation not in self._others:
                opened = await asyncio.to_thread(self._make, organisation)
                self._others[organisation] = opened
                with acting_as(Caller(organisation_id=organisation)):  # and so do its tasks
                    await self._aim(opened)
                    opened.start()
            return self._others[organisation]

    async def active(self) -> int:
        return await (await self.ours()).active()

    def services(self) -> list[tuple[str, MonitoringService]]:
        """Of each organisation whose alerts run here."""
        every = {FIRST_ORGANISATION: self.first, **self._others}
        return [(organisation, alerts.service) for organisation, alerts in every.items()]

    async def aim(self) -> None:
        """After the caller's organisation changed where its alerts go."""
        await (await self.ours()).aim(self._targets)

    async def _aim(self, alerts: Alerts) -> None:
        """While the database is away the messages wait, or go where they went before."""
        try:
            await alerts.aim(self._targets)
        except SQLAlchemyError as error:
            log.warning("alert_targets_unreadable", error=type(error).__name__)

    def tools(self) -> Iterable[Tool]:
        # Every service has the same tools, so those of the first describe them all.
        return [self._ours_of(tool) for tool in self.first.tools.values()]

    def _ours_of(self, tool: Tool) -> Tool:
        async def run(arguments: Any) -> ToolResult:
            return await (await self.ours()).tools[tool.name].handler(arguments)

        return replace(tool, handler=run)

    async def status(self) -> tuple[Health, str]:
        return await (await self.ours()).connector.status()

    async def start(self) -> None:
        with acting_as(Caller()):
            await self._aim(self.first)
        self.first.start()
        self._task = asyncio.create_task(self._look())

    async def _look(self) -> None:
        """Alerts must fire also when nobody of the organisation is signed in after a start."""
        while True:
            try:
                wanted = set(await self._organisations()) - {FIRST_ORGANISATION}
                for organisation in wanted - self._others.keys():
                    with acting_as(Caller(organisation_id=organisation)):
                        await self.ours()
                # Another process may have changed them. One that couldn't be read is tried again.
                for organisation, alerts in (
                    (FIRST_ORGANISATION, self.first),
                    *self._others.items(),
                ):
                    with acting_as(Caller(organisation_id=organisation)):
                        await self._aim(alerts)
                for organisation in self._others.keys() - wanted:  # suspended
                    async with self._opening:
                        closing = self._others.pop(organisation)
                    await closing.close()
            except Exception:  # the database may be away; the next round tries again
                log.exception("alerts_of_organisations_failed")
            await asyncio.sleep(self._look_every)

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        await asyncio.gather(*(alerts.close() for alerts in (self.first, *self._others.values())))


def file_of(path: Path, organisation: str) -> Path:
    """Beside the first one's: ``monitoring.db`` and ``monitoring-<id>.db``."""
    if organisation == FIRST_ORGANISATION:
        return path
    return path.with_name(f"{path.stem}-{organisation}{path.suffix}")
