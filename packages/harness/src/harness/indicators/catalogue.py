"""Every indicator by name, with its settings, and how a request writes one down.

``ema:length=50`` is an indicator with a setting, ``macd.signal:fast=8`` one of its lines. A setting
that is left out has its usual value.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal, cast

from pydantic import BaseModel, Field

from harness.indicators import maths
from harness.indicators.bars import Array, Bars, Period
from harness.tools import ToolInputError

Value = int | float | str
Settings = Mapping[str, Any]
MAX_LENGTH = 500
MAX_SLOW_LENGTH = 200
"""For the formulas that take longer with a longer window."""


class IndicatorSetting(BaseModel):
    name: str
    label: str
    kind: Literal["whole", "number", "choice"]
    default: int | float | str
    minimum: float | None = None
    maximum: float | None = None
    choices: list[str] = Field(default=[], description="Only for `choice`.")


class IndicatorLine(BaseModel):
    name: str
    label: str


class Indicator(BaseModel):
    id: str
    name: str
    description: str
    placement: Literal["price", "pane"] = Field(
        description="`price` has the scale of the price and goes over it."
    )
    settings: list[IndicatorSetting]
    lines: list[IndicatorLine] = Field(description="The first is the main one.")


@dataclass(frozen=True, slots=True)
class Spec:
    """An indicator with every setting filled in, and one of its lines."""

    id: str
    line: str
    settings: tuple[tuple[str, Value], ...]

    @property
    def text(self) -> str:
        """The shortest way to write it, the same for the same request."""
        known = CATALOGUE[self.id]
        usual = {s.name: s.default for s in known.settings}
        changed = [f"{name}={value}" for name, value in self.settings if value != usual[name]]
        line = "" if self.line == known.lines[0].name else f".{self.line}"
        return f"{self.id}{line}" + (f":{','.join(changed)}" if changed else "")


_Formula = Callable[[Bars, Settings], tuple[Array, ...]]
CATALOGUE: dict[str, Indicator] = {}
_FORMULAS: dict[str, _Formula] = {}

_SOURCES = ["close", "open", "high", "low", "hl2", "hlc3", "ohlc4", "volume"]
_PERIODS = ["auto", "day", "week", "month", "quarter", "year"]


def _length(
    default: int, name: str = "length", label: str = "Length", most: int = MAX_LENGTH
) -> Any:
    return IndicatorSetting(
        name=name, label=label, kind="whole", default=default, minimum=1, maximum=most
    )


def _times(default: float, name: str, label: str) -> Any:
    return IndicatorSetting(
        name=name, label=label, kind="number", default=default, minimum=0.1, maximum=20
    )


def _choice(default: str, name: str, label: str, choices: list[str]) -> Any:
    return IndicatorSetting(name=name, label=label, kind="choice", default=default, choices=choices)


def _source(default: str = "close") -> Any:
    return _choice(default, "source", "Source", _SOURCES)


def _add(
    id: str,
    name: str,
    description: str,
    placement: Literal["price", "pane"],
    settings: list[IndicatorSetting],
    lines: dict[str, str],
    formula: _Formula,
) -> None:
    CATALOGUE[id] = Indicator(
        id=id,
        name=name,
        description=description,
        placement=placement,
        settings=settings,
        lines=[IndicatorLine(name=key, label=label) for key, label in lines.items()],
    )
    _FORMULAS[id] = formula


def _priced(bars: Bars, source: str) -> Array:
    match source:
        case "hl2":
            return cast("Array", (bars.high + bars.low) / 2)
        case "hlc3":
            return cast("Array", (bars.high + bars.low + bars.close) / 3)
        case "ohlc4":
            return cast("Array", (bars.open + bars.high + bars.low + bars.close) / 4)
    return cast("Array", getattr(bars, source))


def _period(chosen: str, bars: Bars, *, day: tuple[str, ...], daily: Period) -> Period:
    """``auto`` follows the bars: a longer bar needs a longer period around it."""
    if chosen != "auto":
        return cast("Period", chosen)
    if bars.interval in day:
        return "day"
    if bars.interval == "1h":
        return "week"
    return daily if bars.interval == "1d" else "year"


def _average(id: str, name: str, description: str, most: int, default: int, formula: Any) -> None:
    def run(bars: Bars, s: Settings) -> tuple[Array, ...]:
        return (formula(_priced(bars, s["source"]), s["length"]),)

    settings = [_length(default, most=most), _source()]
    _add(id, name, description, "price", settings, {"value": name}, run)


_average("sma", "Simple moving average", "The plain mean of the last bars.", 500, 20, maths.sma)
_average(
    *("ema", "Exponential moving average", "A mean in which newer bars count more."),
    *(500, 20, maths.ema),
)
_average(
    *("wma", "Weighted moving average", "A mean whose weights fall evenly to the oldest bar."),
    *(MAX_SLOW_LENGTH, 20, maths.wma),
)
_average(
    *("hull", "Hull moving average", "Weighted averages combined so that the line lags less."),
    *(MAX_SLOW_LENGTH, 9, maths.hull),
)
_add(
    "rsi",
    "Relative strength index",
    "How much of the recent movement was up, 0 to 100, by Wilder's smoothing.",
    "pane",
    [_length(14), _source()],
    {"value": "RSI"},
    lambda b, s: (maths.rsi(_priced(b, s["source"]), s["length"]),),
)
_add(
    "macd",
    "MACD",
    "The gap between a fast and a slow exponential average, and the average of that gap.",
    "pane",
    [
        _length(12, "fast", "Fast length"),
        _length(26, "slow", "Slow length"),
        _length(9, "signal", "Signal length"),
        _source(),
    ],
    {"macd": "MACD", "signal": "Signal", "histogram": "Histogram"},
    lambda b, s: maths.macd(_priced(b, s["source"]), s["fast"], s["slow"], s["signal"]),
)
_add(
    "bollinger",
    "Bollinger Bands",
    "An average with a band of standard deviations around it. `percent_b` is 0 at the lower band "
    "and 1 at the upper; `width` is the distance between them in percent of the average.",
    "price",
    [_length(20), _times(2.0, "deviations", "Deviations"), _source()],
    {
        **{"middle": "Middle", "upper": "Upper", "lower": "Lower"},
        **{"percent_b": "%B", "width": "Width"},
    },
    lambda b, s: maths.bollinger(_priced(b, s["source"]), s["length"], s["deviations"]),
)
_add(
    "atr",
    "Average true range",
    "How far the price usually moves in one bar, gaps included, in rupees.",
    "pane",
    [_length(14)],
    {"value": "ATR"},
    lambda b, s: (maths.atr(b, s["length"]),),
)
_add(
    "adx",
    "Average directional index",
    "How strong the trend is, whichever way it goes, with the two directional lines.",
    "pane",
    [_length(14), _length(14, "smoothing", "ADX smoothing")],
    {"adx": "ADX", "plus_di": "+DI", "minus_di": "-DI"},
    lambda b, s: maths.adx(b, s["length"], s["smoothing"]),
)
_add(
    "stochastic",
    "Stochastic",
    "Where the close stands between the lowest and highest price of the last bars, 0 to 100.",
    "pane",
    [_length(14), _length(1, "smooth", "%K smoothing"), _length(3, "signal", "%D smoothing")],
    {"k": "%K", "d": "%D"},
    lambda b, s: maths.stochastic(b, s["length"], s["smooth"], s["signal"]),
)
_add(
    "vwap",
    "Volume-weighted average price",
    "The average price paid since the period began. `auto` starts again each day on intraday bars, "
    "each month on daily bars and each year on longer ones.",
    "price",
    [_choice("auto", "anchor", "Starts again each", _PERIODS)],
    {"value": "VWAP"},
    lambda b, s: (
        maths.vwap(b, _period(s["anchor"], b, day=("1m", "5m", "15m", "1h"), daily="month")),
    ),
)
_add(
    "supertrend",
    "Supertrend",
    "A stop line some true ranges from the price. `trend` is 1 while it is under the price, "
    "else -1.",
    "price",
    [_length(10, label="ATR length"), _times(3.0, "factor", "Factor")],
    {"value": "Supertrend", "trend": "Trend"},
    lambda b, s: maths.supertrend(b, s["length"], s["factor"]),
)
_add(
    "obv",
    "On-balance volume",
    "Volume added on bars that rose and taken off on bars that fell, since the first price.",
    "pane",
    [],
    {"value": "OBV"},
    lambda b, s: (maths.obv(b),),
)
_add(
    "ichimoku",
    "Ichimoku cloud",
    "`span_a` and `span_b` are the cloud at this bar. `lead_a` and `lead_b` are the part that this "
    "bar adds, drawn `displacement` - 1 bars ahead. The lagging span is the close drawn as far "
    "back.",
    "price",
    [
        _length(9, "conversion", "Conversion line length"),
        _length(26, "base", "Base line length"),
        _length(52, "span", "Leading span B length"),
        _length(26, "displacement", "Displacement"),
    ],
    {
        **{"conversion": "Conversion line", "base": "Base line"},
        **{"span_a": "Leading span A", "span_b": "Leading span B"},
        **{"lead_a": "Leading span A, ahead", "lead_b": "Leading span B, ahead"},
    },
    lambda b, s: maths.ichimoku(b, s["conversion"], s["base"], s["span"], s["displacement"]),
)
_add(
    "pivots",
    "Pivot points",
    "Levels from the high, low and close of the period before. `auto` is the day before up to 15 "
    "minute bars, the week before on 1 hour, the month before on daily and the year before on "
    "longer.",
    "price",
    [
        _choice("traditional", "method", "Method", ["traditional", "fibonacci"]),
        _choice("auto", "period", "Period", _PERIODS),
    ],
    {
        **{"pivot": "P", "r1": "R1", "r2": "R2", "r3": "R3"},
        **{"s1": "S1", "s2": "S2", "s3": "S3"},
    },
    lambda b, s: maths.pivots(
        b, s["method"], _period(s["period"], b, day=("1m", "5m", "15m"), daily="month")
    ),
)
_add(
    "cci",
    "Commodity channel index",
    "How far the price is from its average, in units of its usual distance.",
    "pane",
    [_length(20, most=MAX_SLOW_LENGTH), _source("hlc3")],
    {"value": "CCI"},
    lambda b, s: (maths.cci(_priced(b, s["source"]), s["length"]),),
)
_add(
    "williams_r",
    "Williams %R",
    "Where the close stands below the highest price of the last bars, -100 to 0.",
    "pane",
    [_length(14)],
    {"value": "%R"},
    lambda b, s: (maths.williams_r(b, s["length"]),),
)
_add(
    "mfi",
    "Money flow index",
    "An RSI that counts the money traded, 0 to 100.",
    "pane",
    [_length(14)],
    {"value": "MFI"},
    lambda b, s: (maths.mfi(b, s["length"]),),
)
_add(
    "roc",
    "Rate of change",
    "The change over the last bars, in percent.",
    "pane",
    [_length(9), _source()],
    {"value": "ROC"},
    lambda b, s: (maths.roc(_priced(b, s["source"]), s["length"]),),
)


def _donchian(bars: Bars, s: Settings) -> tuple[Array, ...]:
    top, bottom = maths.highest(bars.high, s["length"]), maths.lowest(bars.low, s["length"])
    return (top + bottom) / 2, top, bottom


def _keltner(bars: Bars, s: Settings) -> tuple[Array, ...]:
    middle = maths.ema(_priced(bars, s["source"]), s["length"])
    reach = s["factor"] * maths.atr(bars, s["atr_length"])
    return middle, middle + reach, middle - reach


_add(
    "donchian",
    "Donchian channels",
    "The highest and lowest price of the last bars, this one included.",
    "price",
    [_length(20)],
    {"middle": "Middle", "upper": "Upper", "lower": "Lower"},
    _donchian,
)
_add(
    "keltner",
    "Keltner channels",
    "An exponential average with a band of true ranges around it.",
    "price",
    [
        _length(20),
        _times(2.0, "factor", "Factor"),
        _length(10, "atr_length", "ATR length"),
        _source(),
    ],
    {"middle": "Middle", "upper": "Upper", "lower": "Lower"},
    _keltner,
)

_SPEC = re.compile(r"([a-z_]+)(?:\.([a-z0-9_]+))?(?::([a-z0-9_=.,]+))?")


def parse(text: str) -> Spec:
    found = _SPEC.fullmatch(text.strip())
    if found is None:
        raise ToolInputError("Write an indicator as rsi, ema:length=50 or macd.signal:fast=8.")
    id, line, written = found.groups()
    known = CATALOGUE.get(id)
    if known is None:
        raise ToolInputError(f"There is no indicator {id}. There are {', '.join(CATALOGUE)}.")
    lines = [option.name for option in known.lines]
    if line is not None and line not in lines:
        raise ToolInputError(f"{known.name} has no line {line}. It has {', '.join(lines)}.")
    given: dict[str, str] = {}
    for part in written.split(",") if written else []:
        name, _, value = part.partition("=")
        if name in given:
            raise ToolInputError(f"{known.name} got {name} twice.")
        given[name] = value
    chosen = tuple((s.name, _chosen(known, s, given.pop(s.name, None))) for s in known.settings)
    if given:
        names = ", ".join(s.name for s in known.settings) or "no settings"
        raise ToolInputError(f"{known.name} has no setting {next(iter(given))}. It has {names}.")
    return Spec(id, line or lines[0], chosen)


def _chosen(known: Indicator, setting: IndicatorSetting, written: str | None) -> Value:
    if written is None:
        return setting.default
    if setting.kind == "choice":
        if written in setting.choices:
            return written
        needs = f"one of {', '.join(setting.choices)}"
    else:
        low, high = cast("float", setting.minimum), cast("float", setting.maximum)
        whole = setting.kind == "whole"
        if re.fullmatch(r"\d{1,6}" if whole else r"\d{1,6}(\.\d{1,6})?", written):
            value = int(written) if whole else float(written)
            if low <= value <= high:
                return value
        needs = f"a {'whole ' if whole else ''}number from {low:g} to {high:g}"
    raise ToolInputError(f"{setting.name} of {known.name} needs {needs}.")


def compute(bars: Bars, spec: Spec) -> dict[str, Array]:
    """Every line of the indicator, each in the shape of the bars."""
    values = _FORMULAS[spec.id](bars, dict(spec.settings))
    return {line.name: array for line, array in zip(CATALOGUE[spec.id].lines, values, strict=True)}
