"""What the API sends: the list of indicators, their values for one stock, and a scan of all."""

from __future__ import annotations

import operator
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from harness.domain import DataMeta
from harness.indicators.bars import Array, Bars, DailyInterval, Interval, intraday_bars, read_bars
from harness.indicators.catalogue import CATALOGUE, Indicator, Spec, compute, parse
from harness.market import FIELDS, MarketDataProvider
from harness.tools import ToolInputError

DIGITS = 4


class IndicatorList(BaseModel):
    indicators: list[Indicator]


CATALOGUE_VIEW = IndicatorList(indicators=list(CATALOGUE.values()))


class IndicatorValues(BaseModel):
    id: str
    text: str = Field(description="How to ask for exactly this one.")
    settings: dict[str, int | float | str]
    lines: dict[str, list[float | None]] = Field(
        description="A value for each of `times`. Null where there is too little history."
    )


class IndicatorSeries(BaseModel):
    symbol: str
    interval: Interval
    times: list[date] | list[datetime] = Field(
        description="The first session of each bar, or when an intraday bar opens, in UTC."
    )
    indicators: list[IndicatorValues]
    meta: DataMeta


class IndicatorScanRow(BaseModel):
    symbol: str
    name: str
    sector: str
    values: list[float | None] = Field(description="One for each of `columns`, at the newest bar.")


class IndicatorScan(BaseModel):
    """One page of the stocks that pass every filter, in the order of the instrument list."""

    interval: DailyInterval
    columns: list[str]
    rows: list[IndicatorScanRow]
    total: int
    meta: DataMeta


def parse_many(texts: Sequence[str]) -> list[Spec]:
    """Whole indicators, each once. The answer has every line, so naming one is a mistake."""
    specs = []
    for text in texts:
        if "." in text.partition(":")[0]:
            raise ToolInputError("Leave out the line: the answer has every line of the indicator.")
        specs.append(parse(text))
    return list(dict.fromkeys(specs))


def _listed(values: Array) -> list[float | None]:
    rounded = np.round(values, DIGITS)
    return [
        value if ok else None
        for value, ok in zip(rounded.tolist(), np.isfinite(rounded).tolist(), strict=True)
    ]


def _values(bars: Bars, specs: Sequence[Spec], shown: slice) -> list[IndicatorValues]:
    return [
        IndicatorValues(
            id=spec.id,
            text=spec.text,
            settings=dict(spec.settings),
            lines={name: _listed(line[shown, 0]) for name, line in compute(bars, spec).items()},
        )
        for spec in specs
    ]


def _no_values(specs: Sequence[Spec]) -> list[IndicatorValues]:
    """For a feed that has no bar yet."""
    return [
        IndicatorValues(
            id=spec.id,
            text=spec.text,
            settings=dict(spec.settings),
            lines={line.name: [] for line in CATALOGUE[spec.id].lines},
        )
        for spec in specs
    ]


def indicator_series(
    provider: MarketDataProvider,
    symbol: str,
    specs: Sequence[Spec],
    *,
    interval: DailyInterval,
    days: int,
) -> IndicatorSeries:
    """The bars of the last ``days`` days. Older ones are read too, so ``days`` changes no value."""
    bars = read_bars(provider, [symbol], interval)
    since = np.datetime64(provider.last_session() - timedelta(days=days), "D")
    rows = np.flatnonzero(np.isfinite(bars.close[:, 0]) & (bars.days[:, 0] >= since))
    shown = slice(int(rows[0]), None) if len(rows) else slice(0, 0)
    return IndicatorSeries(
        symbol=symbol,
        interval=interval,
        times=bars.days[shown, 0].tolist(),
        indicators=_values(bars, specs, shown),
        meta=provider.meta(),
    )


def intraday_series(
    provider: MarketDataProvider,
    symbol: str,
    specs: Sequence[Spec],
    *,
    interval: Interval,
    rows: Sequence[Mapping[str, Any]],
    days: Sequence[date],
    meta: DataMeta,
) -> IndicatorSeries:
    """``rows`` are the live feed's bars of one day, each with the ``time`` it opens, and ``days``
    that day in India for each. Only pivots know more than those bars."""
    bars = intraday_bars(
        rows, days, interval, provider.panel([symbol], end=provider.last_session())
    )
    return IndicatorSeries(
        symbol=symbol,
        interval=interval,
        times=[row["time"] for row in rows],
        indicators=_values(bars, specs, slice(None)) if rows else _no_values(specs),
        meta=meta,
    )


_COMPARE: dict[str, Callable[[Any, Any], Any]] = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
}
_CROSS = {"crosses_above": (operator.le, operator.gt), "crosses_below": (operator.ge, operator.lt)}
_NUMBER = re.compile(r"-?\d{1,15}(\.\d{1,6})?")
Operand = float | str | Spec


@dataclass(frozen=True, slots=True)
class Filter:
    left: Operand
    compare: str
    right: Operand

    @property
    def text(self) -> str:
        return f"{_named(self.left)} {self.compare} {_named(self.right)}"


def _named(operand: Operand) -> str:
    return operand.text if isinstance(operand, Spec) else str(operand)


def _operand(text: str) -> Operand:
    if _NUMBER.fullmatch(text):
        return float(text)
    return text if text in FIELDS else parse(text)


def parse_columns(texts: Sequence[str]) -> list[Operand]:
    """Values to show of every stock: prices, volume, or lines of indicators."""
    found = [_operand(text.strip()) for text in texts]
    if any(isinstance(one, float) for one in found):
        raise ToolInputError("A column needs a price or an indicator, not a number.")
    return list(dict.fromkeys(found))


def parse_filters(texts: Sequence[str]) -> list[Filter]:
    found = []
    for text in texts:
        parts = text.split()
        if len(parts) != 3 or parts[1] not in {*_COMPARE, *_CROSS}:
            raise ToolInputError(
                "Write a filter as two values with <, <=, >, >=, crosses_above or crosses_below "
                "between them, with spaces: rsi < 30, or close crosses_above ema:length=200."
            )
        one = Filter(_operand(parts[0]), parts[1], _operand(parts[2]))
        if isinstance(one.left, float) and isinstance(one.right, float):
            raise ToolInputError("A filter needs a price or an indicator on one side.")
        found.append(one)
    return list(dict.fromkeys(found))


def scan(
    provider: MarketDataProvider,
    filters: Sequence[Filter],
    *,
    columns: Sequence[Operand] = (),
    interval: DailyInterval,
    limit: int,
    offset: int = 0,
) -> IndicatorScan:
    """The stocks whose newest bar passes every filter. A value that isn't known passes none.

    ``columns`` are shown without deciding anything. Those of the filters come after them.
    """
    instruments = provider.instruments()
    bars = read_bars(provider, [i.symbol for i in instruments], interval)
    traded = np.isfinite(bars.daily["close"].to_numpy()[-1])
    computed: dict[Spec, dict[str, Array]] = {}

    def last_two(operand: Operand) -> Array:
        """The bar before the newest one, and the newest, of each stock."""
        if isinstance(operand, float):
            return np.full((2, len(instruments)), operand)
        if isinstance(operand, str):
            values: Array = getattr(bars, operand)
        else:
            whole = replace(operand, line="")  # the lines of one indicator are worked out together
            if whole not in computed:
                computed[whole] = compute(bars, whole)
            values = computed[whole][operand.line]
        return values[-2:] if len(values) > 1 else np.vstack([values * np.nan, values])

    passed = traded.copy()
    shown = {_named(one): last_two(one)[1] for one in columns}
    for one in filters:
        left, right = last_two(one.left), last_two(one.right)
        if one.compare in _CROSS:
            was, now = _CROSS[one.compare]
            passed &= was(left[0], right[0]) & now(left[1], right[1])
        else:
            passed &= _COMPARE[one.compare](left[1], right[1])
        for operand, values in ((one.left, left), (one.right, right)):
            if not isinstance(operand, float):
                shown[_named(operand)] = values[1]

    found = np.flatnonzero(passed)
    page = found[offset : offset + limit]
    listed = [_listed(values[page]) for values in shown.values()]
    meta = provider.meta()
    if missing := int((~traded).sum()):
        meta.issues.append(f"{missing} stocks without a price in the newest session are left out.")
    return IndicatorScan(
        interval=interval,
        columns=list(shown),
        rows=[
            IndicatorScanRow(
                symbol=instruments[i].symbol,
                name=instruments[i].name,
                sector=instruments[i].sector,
                values=[column[row] for column in listed],
            )
            for row, i in enumerate(page.tolist())
        ],
        total=len(found),
        meta=meta,
    )
