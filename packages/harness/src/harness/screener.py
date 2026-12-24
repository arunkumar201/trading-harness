"""One row of figures for every stock, to filter and sort by.

Everything comes from daily bars up to the newest finished session, and from no later price. A stock
without a price in that session has no row: its old price would pass for today's.

``screen`` applies the filters of the web app's screener, whose code is in
``apps/web/src/features/screener/screen.ts``. The tests of both read ``tests/screen_cases.json``, so
that the same filters give the same stocks from the chat and on the screen.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal, Self
from zlib import crc32

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field, field_validator, model_validator

from harness.domain import DataMeta, Instrument
from harness.market import MarketDataProvider, Panel
from harness.tools import ToolInput

HISTORY_DAYS = 400
YEAR_DAYS = 365
RSI_PERIOD = 14
SMA_PERIOD = 50
USUAL_SESSIONS = 20
NAMES_SHOWN = 5


class ScreenerRow(BaseModel):
    symbol: str
    name: str
    sector: str
    last: float = Field(description="Close of the newest session.")
    change_pct: float = Field(description="From the stock's previous close, percent.")
    volume: int
    volume_ratio: float | None = Field(
        description="Volume over the mean of the 20 sessions before. Null under 21 sessions."
    )
    delivery_pct: float | None = Field(
        description="Percent of the traded shares that were delivered. Null when none is loaded."
    )
    rsi_14: float | None = Field(description="Wilder's RSI. Null under 15 sessions.")
    sma_50: float | None = Field(description="Mean of the last 50 closes. Null under 50 sessions.")
    high_52w: float = Field(description="Highest price of the last 365 days, or since listing.")
    low_52w: float = Field(description="Lowest price of the last 365 days, or since listing.")


class MarketFlows(BaseModel):
    """What institutions bought less what they sold in the newest session, over the whole market."""

    fii_net_cr: float = Field(description="Foreign institutions, in crore rupees.")
    dii_net_cr: float = Field(description="Indian institutions, in crore rupees.")


class ScreenerData(BaseModel):
    """One page of the stocks, in the order of the instrument list. ``total`` counts every page."""

    rows: list[ScreenerRow]
    total: int
    flows: MarketFlows | None = Field(description="Null when none are loaded.")
    meta: DataMeta


def screener(provider: MarketDataProvider, *, limit: int, offset: int = 0) -> ScreenerData:
    instruments = provider.instruments()
    meta = provider.meta()
    newest = provider.last_session()
    symbols = [i.symbol for i in instruments]
    panel = provider.panel(symbols, start=newest - timedelta(days=HISTORY_DAYS), end=newest)
    a_year_ago = pd.Timestamp(newest - timedelta(days=YEAR_DAYS))
    year = panel["close"].index > a_year_ago
    rows, left = [], []
    for column, instrument in enumerate(instruments):
        row = _row(instrument, panel, column, year)
        # shortcut: nothing loads real delivery shares or flows, so only made-up prices have them;
        # read them from the price store once a daily job fills it.
        if row is not None and provider.synthetic:
            row.delivery_pct = _sample(f"delivery {row.symbol}", newest, 20, 80)
        if row is None:
            left.append(instrument.symbol)
        else:
            rows.append(row)
    if left:
        more = f" and {len(left) - NAMES_SHOWN} more" if len(left) > NAMES_SHOWN else ""
        meta.issues.append(f"No usable price history for {', '.join(left[:NAMES_SHOWN])}{more}.")
    flows = None
    if provider.synthetic:
        flows = MarketFlows(
            fii_net_cr=_sample("fii", newest, -4000, 4000),
            dii_net_cr=_sample("dii", newest, -4000, 4000),
        )
    return ScreenerData(rows=rows[offset : offset + limit], total=len(rows), flows=flows, meta=meta)


def _sample(name: str, day: date, low: float, high: float) -> float:
    """A made-up figure, the same each time for a name and a day."""
    random = np.random.default_rng([crc32(name.encode()), day.toordinal()])
    return round(float(random.uniform(low, high)), 2)


def _row(instrument: Instrument, panel: Panel, column: int, year: np.ndarray) -> ScreenerRow | None:
    """None without a price in the newest session and an earlier one to compare it with."""
    prices = panel["close"].to_numpy()[:, column]
    traded = np.isfinite(prices)
    closes = prices[traded].tolist()
    if len(closes) < 2 or not traded[-1] or closes[-2] <= 0:
        return None
    recent = traded & year
    volumes = panel["volume"].to_numpy()[traded, column]
    before = volumes[-USUAL_SESSIONS - 1 : -1]
    usual = float(before.mean()) if len(before) == USUAL_SESSIONS else 0.0
    return ScreenerRow(
        symbol=instrument.symbol,
        name=instrument.name,
        sector=instrument.sector,
        last=round(closes[-1], 4),
        change_pct=round((closes[-1] / closes[-2] - 1) * 100, 4),
        volume=int(volumes[-1]),
        volume_ratio=round(float(volumes[-1]) / usual, 4) if usual > 0 else None,
        delivery_pct=None,
        rsi_14=_rsi(closes),
        sma_50=round(sum(closes[-SMA_PERIOD:]) / SMA_PERIOD, 4)
        if len(closes) >= SMA_PERIOD
        else None,
        high_52w=round(float(panel["high"].to_numpy()[recent, column].max()), 4),
        low_52w=round(float(panel["low"].to_numpy()[recent, column].min()), 4),
    )


def _rsi(closes: Sequence[float]) -> float | None:
    """The chart's RSI: a plain mean of the first 14 changes, then Wilder's smoothing."""
    if len(closes) <= RSI_PERIOD:
        return None
    gain = loss = 0.0
    for i in range(1, len(closes)):
        change = closes[i] - closes[i - 1]
        weight = min(i, RSI_PERIOD)
        gain += (max(change, 0.0) - gain) / weight
        loss += (max(-change, 0.0) - loss) / weight
    return round(100 * gain / (gain + loss), 4) if gain + loss else 50.0


Preset = Literal[
    "gainers",
    "losers",
    "oversold",
    "overbought",
    "above_sma",
    "near_high",
    "high_volume",
    "high_delivery",
]


@dataclass(frozen=True, slots=True)
class _Rule:
    label: str
    sort: str
    """The figure to order by, named as a column of the web app."""
    descending: bool
    figure: Callable[[ScreenerRow], float | None]
    matches: Callable[[float], bool]


def _vs_sma(row: ScreenerRow) -> float | None:
    return (row.last / row.sma_50 - 1) * 100 if row.sma_50 else None


def _below_high(row: ScreenerRow) -> float | None:
    if row.high_52w <= 0:
        return None
    return max(0.0, ((row.high_52w - row.last) / row.high_52w) * 100)


# The names, limits and labels of the buttons on the screen.
_RULES: dict[Preset, _Rule] = {
    "gainers": _Rule("Gainers", "change_pct", True, lambda r: r.change_pct, lambda v: v > 0),
    "losers": _Rule("Losers", "change_pct", False, lambda r: r.change_pct, lambda v: v < 0),
    "oversold": _Rule("RSI under 30", "rsi_14", False, lambda r: r.rsi_14, lambda v: v < 30),
    "overbought": _Rule("RSI over 70", "rsi_14", True, lambda r: r.rsi_14, lambda v: v > 70),
    "above_sma": _Rule("Above SMA 50", "vs_sma_50", True, _vs_sma, lambda v: v > 0),
    "near_high": _Rule("Near 52w high", "below_high", False, _below_high, lambda v: v <= 5),
    "high_volume": _Rule(
        "Volume over 1.5x usual", "volume_ratio", True, lambda r: r.volume_ratio, lambda v: v > 1.5
    ),
    "high_delivery": _Rule(
        "Delivery over 60%", "delivery_pct", True, lambda r: r.delivery_pct, lambda v: v > 60
    ),
}
_OPPOSITES: tuple[tuple[Preset, Preset], ...] = (("gainers", "losers"), ("oversold", "overbought"))


class ScreenFilters(ToolInput):
    """What the screener's filter bar can hold."""

    text: str = Field(
        default="", max_length=80, description="Part of a symbol or company name, such as Tata."
    )
    sector: str | None = Field(
        default=None, max_length=80, description="One sector, such as Banks or IT."
    )
    presets: list[Preset] = Field(
        default=[],
        max_length=len(_RULES),
        description="All must match. gainers: up on the day. losers: down on the day. oversold: "
        "RSI under 30. overbought: RSI over 70. above_sma: above the 50-day average. near_high: "
        "within 5% of the 52-week high. high_volume: over 1.5 times the usual volume. "
        "high_delivery: over 60% of the traded shares delivered. The first one sets the order.",
    )

    @field_validator("sector")
    @classmethod
    def _no_empty_sector(cls, value: str | None) -> str | None:
        """A model often fills a field it does not use with "", which would match no stock."""
        return (value or "").strip() or None

    @model_validator(mode="after")
    def _can_match(self) -> Self:
        for one, other in _OPPOSITES:
            if one in self.presets and other in self.presets:
                raise ValueError(f"no stock can match both {one} and {other}")
        self.presets = list(dict.fromkeys(self.presets))
        return self

    @property
    def labels(self) -> list[str]:
        """The filters in the words of the screen."""
        words = [f'"{self.text.strip()}"'] if self.text.strip() else []
        words += [self.sector] if self.sector else []
        return words + [_RULES[preset].label for preset in self.presets]


class ScreenSort(BaseModel):
    key: str
    descending: bool


def screen(
    rows: Sequence[ScreenerRow], filters: ScreenFilters
) -> tuple[list[ScreenerRow], ScreenSort]:
    """The rows that match, and their order. ``sector`` is written as in the rows."""
    text = filters.text.strip().lower()
    rules = [_RULES[preset] for preset in filters.presets]

    def fits(row: ScreenerRow) -> bool:
        return (
            (text in row.symbol.lower() or text in row.name.lower())
            and filters.sector in (None, row.sector)
            and all((v := rule.figure(row)) is not None and rule.matches(v) for rule in rules)
        )

    order = rules[0] if rules else _RULES["gainers"]
    sign = -1 if order.descending else 1
    found = sorted(filter(fits, rows), key=lambda r: (sign * (order.figure(r) or 0.0), r.symbol))
    return found, ScreenSort(key=order.sort, descending=order.descending)
