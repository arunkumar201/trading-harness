"""Checks the price and volume alerts on each session's close, where there are no live prices.

One job for each session, ``daily_alerts:2026-12-21``: from 18:00 IST, every 5 minutes until the
prices of that session are there, and before the next one opens. After that the prices are old, so
nothing is checked and the job fails, which raises the alert JobsFailing.

It saves what fired where the alerts of each organisation are kept, and the API sends it. An
alert that is made after the check waits for the next session.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal

import numpy as np
import structlog
from harness.calendar import IST, SessionCalendar
from harness.market import MarketDataProvider, Panel
from harness.tools import ToolError
from harness_market import Announcement, AnnouncementStore
from harness_market.session import EXTRA_HOLIDAYS
from harness_monitoring.daily import DayCheck
from harness_monitoring.db import Storage
from harness_monitoring.harness_bridge import HarnessCalendar

from harness_api.alert_storage import Home, open_home
from harness_api.alerts import FeedClock
from harness_api.data_status import due_at
from harness_api.forecasts import next_open
from harness_api.services import Services
from harness_api.worker.queue import NewJob, utc_now
from harness_api.worker.runner import Failed, JobFunction, NotYet, Run, in_thread

log = structlog.get_logger("harness_api.worker.jobs.daily_alerts")

KIND = "daily_alerts"
_LOOK_AGAIN = timedelta(minutes=5)
_ANNOUNCED_BY = time(21, 0)
"""IST. From then on an alert no longer waits for the announcements."""
_HISTORY = timedelta(days=330)
"""Holds the 200 sessions that a volume alert may look back."""
_ANNOUNCEMENTS = 20_000
"""The newest of all companies: weeks of them, even when results are out."""
_SHOWN = 3
_LONGEST = 200


@dataclass(frozen=True, slots=True)
class _Close:
    price: Decimal
    volume: int
    prev_close: Decimal | None
    volumes: list[int]


class DailyAlerts:
    def __init__(
        self,
        home: Callable[[], Home],
        provider: MarketDataProvider,
        announcements: AnnouncementStore,
        organisations: Callable[[], Awaitable[Iterable[str]]],
        *,
        wait: bool = False,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        """``home`` opens where the alerts are kept, for one run. ``organisations`` gives the ids
        of those that are not suspended. ``wait`` says that the worker loads the day's announcements
        too."""
        self._home = home
        self._provider = provider
        self._announcements = announcements
        self._organisations = organisations
        self._wait = wait
        self._clock = clock
        self._calendar = SessionCalendar(EXTRA_HOLIDAYS)

    def functions(self) -> Mapping[str, JobFunction]:
        return {KIND: self._run}

    def plan(self, now: datetime) -> list[NewJob]:
        """The last session, until the next one opens."""
        day = self._calendar.last_completed_session(now)
        if now >= next_open(self._calendar, day):
            return []
        return [NewJob(f"{KIND}:{day}", KIND, {"day": day.isoformat()}, due_at(day))]

    async def _run(self, run: Run) -> None:
        day = date.fromisoformat(run.payload["day"])
        if self._clock() >= next_open(self._calendar, day):
            raise Failed(f"The session after {day} has opened, so its prices are old.")
        if not await in_thread(self._loaded, day):
            raise NotYet(f"The prices of {day} are not there yet.", _LOOK_AGAIN)
        announced = await in_thread(self._announced, day)
        if (
            announced is None
            and self._wait
            and self._clock() < datetime.combine(day, _ANNOUNCED_BY, IST)
        ):
            raise NotYet(f"The announcements of {day} are not there yet.", _LOOK_AGAIN)
        fired = 0
        broken: list[str] = []
        organisations = await self._organisations()
        home = await in_thread(self._home)
        try:
            for organisation in organisations:
                try:
                    fired += await in_thread(self._check, home, organisation, day, announced)
                except Exception:  # one broken file must not cost the others their alerts
                    log.exception("daily_alerts_not_saved", organisation=organisation)
                    broken.append(organisation)
        finally:
            await in_thread(home.close)
        if broken:  # it runs again, and what was saved fires no second time
            raise RuntimeError(f"The alerts of {len(broken)} organisations were not checked.")
        log.info("daily_alerts", day=day.isoformat(), fired=fired)
        await run.save({"status": "ok", "fired": fired})

    def _loaded(self, day: date) -> bool:
        try:
            priced = self._provider.instruments()
            if not priced:  # a fresh install: nothing is loaded
                return False
            # Every stock has a row for each day in the files, also one that didn't trade.
            return len(self._provider.panel([priced[0].symbol], day, day)["close"]) == 1
        except ToolError:  # nothing is loaded at all
            return False

    def _announced(self, day: date) -> dict[str, list[Announcement]] | None:
        """What each company told NSE on ``day``. None when that day was not loaded."""
        try:
            found = self._announcements.newest(limit=_ANNOUNCEMENTS)
        except ToolError as error:  # an alert is worth more without them than not at all
            log.warning("daily_alerts_without_announcements", day=day.isoformat(), error=str(error))
            return None
        if found.synthetic != self._provider.synthetic:  # made-up news never meets real prices
            return None
        said: defaultdict[str, list[Announcement]] = defaultdict(list)
        for item in found.items:
            if item.date == day:
                said[item.symbol].append(item)
        return said or None

    def _check(
        self,
        home: Home,
        organisation: str,
        day: date,
        announced: Mapping[str, list[Announcement]] | None,
    ) -> int:
        storage: Storage | None = home.on_closes(organisation)
        if storage is None:
            return 0
        fired = 0
        clock = FeedClock(self._clock)
        with DayCheck(storage, HarnessCalendar(self._calendar), clock, day) as alerts:
            wanted = {i.removeprefix("NSE:"): i for i in alerts.instruments()}
            closes = self._closes(sorted(wanted), day)
            source = self._provider.meta().source
            for symbol, close in closes.items():
                fired += len(
                    alerts.check(
                        wanted[symbol],
                        close.price,
                        volume=close.volume,
                        prev_close=close.prev_close,
                        volumes=close.volumes,
                        source=source,
                        note="\n".join([*self._split(symbol, day), _news(symbol, day, announced)]),
                        is_sample=self._provider.synthetic,
                    )
                )
        if missing := len(wanted) - len(closes):
            log.warning("daily_alerts_without_price", day=day.isoformat(), stocks=missing)
        return fired

    def _closes(self, symbols: list[str], day: date) -> dict[str, _Close]:
        """Of the stocks that traded on ``day``."""
        known = {i.symbol for i in self._provider.instruments()}
        symbols = [symbol for symbol in symbols if symbol in known]
        if not symbols:
            return {}
        panel = self._provider.panel(symbols, day - _HISTORY, day)
        found = ((symbol, self._close(panel, symbol, day)) for symbol in symbols)
        return {symbol: close for symbol, close in found if close is not None}

    def _close(self, panel: Panel, symbol: str, day: date) -> _Close | None:
        price, volume = panel["close"][symbol], panel["volume"][symbol]
        traded = np.isfinite(price) & (volume > 0)
        price, volume = price[traded], volume[traded]
        if not len(price) or price.index[-1].date() != day:
            return None
        # Without the session before, the move since the last price would pass for one day's.
        dates = panel["close"].index
        whole = len(dates) > 1 and dates[-2].date() >= self._calendar.previous_session(day)
        return _Close(
            price=Decimal(str(price.iloc[-1])),
            volume=int(volume.iloc[-1]),
            prev_close=Decimal(str(price.iloc[-2])) if whole and len(price) > 1 else None,
            volumes=[int(v) for v in volume.iloc[:-1]],
        )

    def _split(self, symbol: str, day: date) -> list[str]:
        return [
            f"A split or bonus counts from this day: 1 share became {action.ratio:g}."
            " A price level that was set before may no longer fit."
            for action in self._provider.share_actions([symbol], day, day)
        ]


def _news(symbol: str, day: date, announced: Mapping[str, list[Announcement]] | None) -> str:
    """The words of the company, as plain text. They may explain the move, and may not."""
    if announced is None:
        return f"The company announcements of {day:%d %b %Y} were not loaded."
    said = list(dict.fromkeys(_short(item) for item in announced.get(symbol, ())))
    if not said:
        return f"No announcement of the company was found for {day:%d %b %Y}."
    lines = [f"The company told NSE on {day:%d %b %Y}, which may or may not be the reason:"]
    lines += [f"- {text}" for text in said[:_SHOWN]]
    if len(said) > _SHOWN:
        lines.append(f"- and {len(said) - _SHOWN} more")
    return "\n".join(lines)


def _short(item: Announcement) -> str:
    text = f"{item.category}: {item.subject}" if item.category else item.subject
    return text if len(text) <= _LONGEST else text[: _LONGEST - 1].rstrip() + "…"


def nightly_alerts(services: Services, clock: Callable[[], datetime] = utc_now) -> DailyAlerts:
    settings = services.settings
    return DailyAlerts(
        lambda: open_home(settings.database_url.get_secret_value(), settings.monitoring_db),
        services.provider,
        services.announcements,
        services.organisations.active,
        wait=services.settings.announcements_sync,
        clock=clock,
    )
