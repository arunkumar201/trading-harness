"""The reading of every stock as one table: filtered, sorted and paged on the server.

Working out a reading takes about 0.05 ms, so the table for all stocks is made at most once per
second and shared by everyone who looks.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import date, datetime
from typing import Any, Literal

from harness.tools import ToolError
from pydantic import BaseModel, ConfigDict

from harness_analysis import score as scoring
from harness_analysis.score import Signal, Trend
from harness_analysis.service import AnalysisService
from harness_analysis.types import Analysis, Status

log = logging.getLogger(__name__)
KEPT_PAGES = 200

SortKey = Literal["score", "change_pct", "rsi", "volume_ratio", "symbol"]
Direction = Literal["bullish", "bearish", "neutral"]


class ScanRow(BaseModel):
    instrument: str
    name: str
    sector: str
    price: float
    change_pct: float | None
    score: int
    signal: Signal
    trend: Trend
    rsi: float
    volume_ratio: float | None
    pattern: str | None
    """The newest candlestick pattern, if the last sessions have one."""
    pattern_direction: str | None
    status: Status


class ScanQuery(BaseModel):
    model_config = ConfigDict(frozen=True)

    signal: Signal | None = None
    trend: Trend | None = None
    pattern: Direction | None = None
    sector: str | None = None
    text: str = ""
    sort: SortKey = "score"
    descending: bool = True
    offset: int = 0
    limit: int = 100


class Scan(BaseModel):
    rows: list[ScanRow]
    total: int
    """How many fit the filters."""
    read: int
    """How many stocks have a reading. Below ``stocks`` while history loads, or lacks days."""
    stocks: int
    loading: bool
    sectors: list[str]
    session: date | None
    price_time: datetime | None
    live: bool
    synthetic: bool
    source: str
    score_version: str
    score_tested: bool
    """False until its record against the market, after costs, is known."""


class ScanBoard:
    def __init__(self, service: AnalysisService, *, max_age: float = 1.0) -> None:
        self._service = service
        self._max_age = max_age
        self._lock = asyncio.Lock()
        self._made = -max_age
        self._rows: list[ScanRow] = []
        self._about: dict[str, Any] = {}
        """What every page of this table says."""
        self._pages: dict[ScanQuery, Scan] = {}
        self._stocks = 0
        self._loading: asyncio.Task[None] | None = None
        self._loads = False
        """Whether that work loads history, and so adds stocks."""
        self._loaded: date | None = None

    async def page(self, query: ScanQuery) -> Scan:
        async with self._lock:
            if time.monotonic() - self._made >= self._max_age:
                await self._make()
                self._made = time.monotonic()
        page = self._pages.get(query)
        if page is None:
            if len(self._pages) >= KEPT_PAGES:
                self._pages.clear()
            page = self._pages[query] = self._page(query)
        # Loading goes on between two tables, so it is looked at each time.
        loading = self._loads and self._loading is not None and not self._loading.done()
        return page.model_copy(update={"loading": loading})

    def _page(self, query: ScanQuery) -> Scan:
        words = query.text.strip().lower()
        found = [
            row
            for row in self._rows
            if query.signal in (None, row.signal)
            and query.trend in (None, row.trend)
            and query.pattern in (None, row.pattern_direction)
            and query.sector in (None, row.sector)
            and (not words or words in f"{row.instrument} {row.name}".lower())
        ]
        return Scan(
            rows=_sorted(found, query)[query.offset : query.offset + query.limit],
            total=len(found),
            read=len(self._rows),
            stocks=self._stocks,
            loading=False,
            score_version=scoring.VERSION,
            score_tested=False,
            **self._about,
        )

    async def _make(self) -> None:
        service = self._service
        listed = {
            f"{i.exchange}:{i.symbol}": i
            for i in await asyncio.to_thread(service.provider.instruments)
        }
        self._prepare(service)
        names = [name for name in service.engine.instruments() if name in listed]
        views = await service.views(names, patterns=False)
        self._stocks = len(listed)
        self._rows = [
            _row(view, listed[view.instrument].name, listed[view.instrument].sector or "")
            for view in views
            if view.technicals is not None
        ]
        made_up = service.provider.synthetic
        self._about = {
            "sectors": sorted({row.sector for row in self._rows if row.sector}),
            "session": max((v.session for v in views), default=None),
            "price_time": max((v.price_time for v in views if v.price_time), default=None),
            "live": any(v.status == "live" for v in views),
            "synthetic": made_up or any(v.synthetic for v in views),
            "source": "Sample prices" if made_up else service.provider.name,
        }
        self._pages.clear()

    def _prepare(self, service: AnalysisService) -> None:
        """What takes long goes on in the background, and the next looks show it.

        A live feed loads every stock before it starts. Without one, this does, once a session.
        Patterns are for each day anew."""
        newest = service.provider.last_session()
        if self._loading is not None and not self._loading.done():
            return
        load = not service.feed_running and self._loaded != newest

        async def work() -> None:
            try:
                if load:
                    await asyncio.to_thread(service.watch_all)
                    self._loaded = newest
                await asyncio.to_thread(service.engine.fill_patterns)
            except ToolError as error:
                log.warning("analysis_history_not_loaded reason=%s", error)

        self._loading = asyncio.create_task(work())
        self._loads = load

    async def close(self) -> None:
        if self._loading is not None:
            self._loading.cancel()
            await asyncio.gather(self._loading, return_exceptions=True)


def _row(view: Analysis, name: str, sector: str) -> ScanRow:
    technicals = view.technicals
    assert technicals is not None  # noqa: S101 - the caller left the others out
    newest = view.patterns[0] if view.patterns else None  # the engine puts the newest first
    return ScanRow(
        instrument=view.instrument,
        name=name,
        sector=sector,
        price=view.price,
        change_pct=view.change_pct,
        score=technicals.score,
        signal=technicals.signal,
        trend=technicals.trend,
        rsi=technicals.rsi.rsi12,
        volume_ratio=view.volume.ratio,
        pattern=newest.name if newest else None,
        pattern_direction=newest.direction if newest else None,
        status=view.status,
    )


def _sorted(rows: list[ScanRow], query: ScanQuery) -> list[ScanRow]:
    """Equal ones by name, so that pages don't overlap. Those without the figure come last."""
    by_name = sorted(rows, key=lambda row: row.instrument)
    if query.sort == "symbol":
        return by_name[::-1] if query.descending else by_name

    def figure(row: ScanRow) -> float:
        value = getattr(row, query.sort)
        return float(value)

    known = [row for row in by_name if getattr(row, query.sort) is not None]
    known.sort(key=figure, reverse=query.descending)
    return known + [row for row in by_name if getattr(row, query.sort) is None]
