"""Each formula against a published example, or a plain loop over one stock from its definition."""

from __future__ import annotations

import math
import re
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from typing import Any

import numpy as np
import pandas as pd
import pytest
from harness.indicators import (
    CATALOGUE,
    compute,
    indicator_series,
    intraday_series,
    parse,
    parse_columns,
    parse_filters,
    parse_many,
    scan,
)
from harness.indicators.bars import Bars, read_bars
from harness.market import FIELDS, Panel
from harness.testing import FrameProvider, frame
from harness.tools import ToolInputError

NAN = float("nan")
Row = tuple[float, float, float, float, float]  # open, high, low, close, volume


class PanelProvider(FrameProvider):
    """All five fields given by the test."""

    def __init__(self, panel: Panel) -> None:
        super().__init__(panel["close"])
        self.fields = panel

    def _panel(self) -> Panel:
        return {name: self.fields[name].iloc[: self.visible] for name in FIELDS}


def random_panel(sessions: int = 160, stocks: int = 3, seed: int = 5) -> Panel:
    """S0 traded every day, S1 missed days here and there, S2 was listed on day 60."""
    rng = np.random.default_rng(seed)
    close = 200 * np.exp(np.cumsum(rng.normal(0, 0.02, (sessions, stocks)), axis=0))
    open_ = close * (1 + rng.normal(0, 0.01, close.shape))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.008, close.shape)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.008, close.shape)))
    volume = np.rint(rng.uniform(1e4, 1e6, close.shape))
    missing = np.zeros(close.shape, dtype=bool)
    missing[::7, 1::3] = True
    missing[:60, 2::3] = True
    given = {"open": open_, "high": high, "low": low, "close": close, "volume": volume}
    return {name: frame(np.where(missing, NAN, values)) for name, values in given.items()}


@pytest.fixture(scope="module")
def provider() -> PanelProvider:
    return PanelProvider(random_panel())


# Plain loops. None stands for "too little history".
Line = list[float | None]


def seeded(xs: Line, length: int, weight: float) -> Line:
    """The mean of the first ``length`` values, then each new one counts for ``weight``."""
    out: Line = []
    seen: list[float] = []
    value: float | None = None
    for x in xs:
        if x is not None:
            seen.append(x)
            if value is not None:
                value = value + weight * (x - value)
            elif len(seen) == length:
                value = sum(seen) / length
        out.append(value)
    return out


def window(xs: Line, length: int, of: Callable[[list[float]], float]) -> Line:
    out: Line = []
    for i in range(len(xs)):
        part = [x for x in xs[max(0, i - length + 1) : i + 1] if x is not None]
        out.append(of(part) if len(part) == length else None)
    return out


def mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def both(a: Line, b: Line, of: Callable[[float, float], float]) -> Line:
    return [None if x is None or y is None else of(x, y) for x, y in zip(a, b, strict=True)]


def changes(xs: list[float]) -> Line:
    return [None, *(b - a for a, b in pairwise(xs))]


def ranges(rows: list[Row]) -> list[float]:
    out = [rows[0][1] - rows[0][2]]
    for (_, _, _, last, _), (_, high, low, _, _) in pairwise(rows):
        out.append(max(high - low, abs(high - last), abs(low - last)))
    return out


def ref_rsi(rows: list[Row], n: int = 14) -> list[Line]:
    moves = changes([r[3] for r in rows])
    up = seeded([None if m is None else max(m, 0) for m in moves], n, 1 / n)
    down = seeded([None if m is None else max(-m, 0) for m in moves], n, 1 / n)
    return [both(up, down, lambda u, d: 100 - 100 / (1 + u / d))]


def ref_macd(rows: list[Row]) -> list[Line]:
    closes: Line = [r[3] for r in rows]
    line = both(seeded(closes, 12, 2 / 13), seeded(closes, 26, 2 / 27), lambda a, b: a - b)
    signal = seeded(line, 9, 2 / 10)
    return [line, signal, both(line, signal, lambda a, b: a - b)]


def ref_bollinger(rows: list[Row]) -> list[Line]:
    closes: Line = [r[3] for r in rows]
    middle = window(closes, 20, mean)
    sd = window(closes, 20, lambda xs: math.sqrt(mean([(x - mean(xs)) ** 2 for x in xs])))
    upper = both(middle, sd, lambda m, s: m + 2 * s)
    lower = both(middle, sd, lambda m, s: m - 2 * s)
    wide = both(upper, lower, lambda u, low: u - low)
    percent = both(both(closes, lower, lambda c, low: c - low), wide, lambda a, b: a / b)
    return [middle, upper, lower, percent, both(wide, middle, lambda w, m: 100 * w / m)]


def ref_adx(rows: list[Row]) -> list[Line]:
    plus: Line = [None]
    minus: Line = [None]
    for old, new in pairwise(rows):
        up, down = new[1] - old[1], old[2] - new[2]
        plus.append(up if up > down and up > 0 else 0.0)
        minus.append(down if down > up and down > 0 else 0.0)
    reach = seeded([None, *ranges(rows)[1:]], 14, 1 / 14)
    di = [both(seeded(x, 14, 1 / 14), reach, lambda a, b: 100 * a / b) for x in (plus, minus)]
    dx = both(di[0], di[1], lambda p, m: 100 * abs(p - m) / (p + m))
    return [seeded(dx, 14, 1 / 14), *di]


def ref_stochastic(rows: list[Row]) -> list[Line]:
    k: Line = [None] * 13
    for i in range(13, len(rows)):
        part = rows[i - 13 : i + 1]
        top, bottom = max(r[1] for r in part), min(r[2] for r in part)
        k.append(100 * (rows[i][3] - bottom) / (top - bottom))
    return [k, window(k, 3, mean)]


def ref_williams(rows: list[Row]) -> list[Line]:
    return [[None if k is None else k - 100 for k in ref_stochastic(rows)[0]]]


def ref_supertrend(rows: list[Row]) -> list[Line]:
    atr = seeded(list(ranges(rows)), 10, 1 / 10)
    line: Line = []
    side: Line = []
    lower = upper = 0.0
    trend: float | None = None
    for i, (_, high, low, close, _) in enumerate(rows):
        reach = atr[i]
        if reach is None:
            line.append(None)
            side.append(None)
            continue
        new_lower, new_upper = (high + low) / 2 - 3 * reach, (high + low) / 2 + 3 * reach
        if trend is None:
            lower, upper, trend = new_lower, new_upper, -1.0 if close <= new_upper else 1.0
        else:
            before = rows[i - 1][3]
            lower = max(lower, new_lower) if before >= lower else new_lower
            upper = min(upper, new_upper) if before <= upper else new_upper
            trend = (
                (1.0 if close >= lower else -1.0)
                if trend == 1
                else (1.0 if close > upper else -1.0)
            )
        side.append(trend)
        line.append(lower if trend == 1 else upper)
    return [line, side]


def ref_obv(rows: list[Row]) -> list[Line]:
    out: Line = [0.0]
    total = 0.0
    for old, new in pairwise(rows):
        total += new[4] if new[3] > old[3] else -new[4] if new[3] < old[3] else 0
        out.append(total)
    return [out]


def ref_ichimoku(rows: list[Row]) -> list[Line]:
    def middle(length: int) -> Line:
        top = window([r[1] for r in rows], length, max)
        return both(top, window([r[2] for r in rows], length, min), lambda a, b: (a + b) / 2)

    quick, steady, slow = middle(9), middle(26), middle(52)
    lead = both(quick, steady, lambda a, b: (a + b) / 2)
    ahead = [([None] * 25 + line)[: len(rows)] for line in (lead, slow)]
    return [quick, steady, *ahead, lead, slow]


def ref_cci(rows: list[Row]) -> list[Line]:
    price: Line = [(r[1] + r[2] + r[3]) / 3 for r in rows]
    return [
        window(
            price,
            20,
            lambda xs: (xs[-1] - mean(xs)) / (0.015 * mean([abs(x - mean(xs)) for x in xs])),
        )
    ]


def ref_mfi(rows: list[Row]) -> list[Line]:
    price = [(r[1] + r[2] + r[3]) / 3 for r in rows]
    flow: Line = [None]
    for old, new, row in zip(price, price[1:], rows[1:], strict=False):
        flow.append(math.copysign(new * row[4], new - old))
    return [
        window(flow, 14, lambda xs: 100 * sum(x for x in xs if x > 0) / sum(abs(x) for x in xs))
    ]


def ref_wma(xs: Line, n: int) -> Line:
    weights = range(1, n + 1)
    return window(
        xs, n, lambda part: sum(w * x for w, x in zip(weights, part, strict=True)) / sum(weights)
    )


def ref_hull(rows: list[Row]) -> list[Line]:
    closes: Line = [r[3] for r in rows]
    return [ref_wma(both(ref_wma(closes, 4), ref_wma(closes, 9), lambda a, b: 2 * a - b), 3)]


def ref_donchian(rows: list[Row]) -> list[Line]:
    top, bottom = window([r[1] for r in rows], 20, max), window([r[2] for r in rows], 20, min)
    return [both(top, bottom, lambda a, b: (a + b) / 2), top, bottom]


def ref_keltner(rows: list[Row]) -> list[Line]:
    middle = seeded([r[3] for r in rows], 20, 2 / 21)
    reach = seeded(list(ranges(rows)), 10, 1 / 10)
    return [
        middle,
        both(middle, reach, lambda m, a: m + 2 * a),
        both(middle, reach, lambda m, a: m - 2 * a),
    ]


REFERENCES: dict[str, Callable[[list[Row]], list[Line]]] = {
    "sma": lambda rows: [window([r[3] for r in rows], 20, mean)],
    "ema": lambda rows: [seeded([r[3] for r in rows], 20, 2 / 21)],
    "wma": lambda rows: [ref_wma([r[3] for r in rows], 20)],
    "hull": ref_hull,
    "rsi": ref_rsi,
    "macd": ref_macd,
    "bollinger": ref_bollinger,
    "atr": lambda rows: [seeded(list(ranges(rows)), 14, 1 / 14)],
    "adx": ref_adx,
    "stochastic": ref_stochastic,
    "supertrend": ref_supertrend,
    "obv": ref_obv,
    "ichimoku": ref_ichimoku,
    "cci": ref_cci,
    "williams_r": ref_williams,
    "mfi": ref_mfi,
    "roc": lambda rows: [
        [None] * 9 + [100 * (b[3] / a[3] - 1) for a, b in zip(rows, rows[9:], strict=False)]
    ],
    "donchian": ref_donchian,
    "keltner": ref_keltner,
}
BY_DAY = {"vwap", "pivots"}  # these need the dates, so they have tests of their own


def test_every_indicator_has_a_reference() -> None:
    assert REFERENCES.keys() | BY_DAY == CATALOGUE.keys()


def rows_of(panel: Panel, symbol: str) -> list[Row]:
    table = pd.DataFrame({name: panel[name][symbol] for name in FIELDS}).dropna()
    return [tuple(row) for row in table.to_numpy().tolist()]  # type: ignore[misc]  # five fields


@pytest.mark.parametrize("name", REFERENCES)
def test_matches_the_plain_loop(provider: PanelProvider, name: str) -> None:
    bars = read_bars(provider, ["S0", "S1", "S2"], "1d")
    lines = compute(bars, parse(name))
    for column, symbol in enumerate(("S0", "S1", "S2")):
        rows = rows_of(provider.fields, symbol)
        expected = REFERENCES[name](rows)
        assert len(expected) == len(lines)
        for (line, got), wanted in zip(lines.items(), expected, strict=True):
            ours = got[:, column]
            assert np.isnan(ours[: len(ours) - len(rows)]).all()
            np.testing.assert_allclose(
                ours[len(ours) - len(rows) :],
                [NAN if x is None else x for x in wanted],
                rtol=1e-8,
                atol=1e-8,
                err_msg=f"{name}.{line} of {symbol}",
            )


def test_rsi_of_the_published_example() -> None:
    """The worked example of Wilder's RSI in the ChartSchool of StockCharts."""
    closes = [
        *(44.3389, 44.0902, 44.1497, 43.6124, 44.3278, 44.8264, 45.0955, 45.4245, 45.8433),
        *(46.0826, 45.8931, 46.0328, 45.6140, 46.2820, 46.2820, 46.0028, 46.0328, 46.4116),
        *(46.2222, 45.6439),
    ]
    got = indicator_series(
        FrameProvider(frame({"A": closes})), "A", parse_many(["rsi"]), interval="1d", days=365
    )
    values = got.indicators[0].lines["value"]
    assert values[:14] == [None] * 14
    assert [round(v, 2) for v in values[14:] if v is not None] == [
        *(70.53, 66.32, 66.55, 69.41, 66.36, 57.97)
    ]


@pytest.mark.parametrize("name", CATALOGUE)
@pytest.mark.parametrize("interval", ["1d", "1w", "1mo"])
def test_a_later_price_changes_no_earlier_value(name: str, interval: Any) -> None:
    panel = random_panel(sessions=400)
    whole = PanelProvider(panel)
    # Up to the end of a month that ends on a Friday, so that no bar is open: 31 January 2025.
    cut = PanelProvider(panel)
    cut.visible = int(panel["close"].index.get_loc(pd.Timestamp("2025-01-31"))) + 1
    now, then = (
        indicator_series(p, "S0", parse_many([name]), interval=interval, days=3000).indicators[0]
        for p in (whole, cut)
    )
    for line, values in then.lines.items():
        assert values == now.lines[line][: len(values)]


def flat_panel(rows: list[Row], start: str) -> Panel:
    return {name: frame({"A": [row[i] for row in rows]}, start) for i, name in enumerate(FIELDS)}


def lines_of(panel: Panel, text: str, interval: Any = "1d") -> dict[str, Any]:
    series = indicator_series(
        PanelProvider(panel), "A", parse_many([text]), interval=interval, days=3000
    )
    return series.indicators[0].lines


def test_vwap_starts_again_with_its_period() -> None:
    # Thursday, Friday, then a new week: 1, 2 and 5 February 2024.
    rows: list[Row] = [(9, 12, 9, 9, 100), (18, 21, 18, 21, 300), (30, 30, 30, 30, 50)]
    panel = flat_panel(rows, "2024-02-01")
    assert lines_of(panel, "vwap:anchor=week")["value"] == [10, 17.5, 30]  # (1000 + 6000) / 400
    assert lines_of(panel, "vwap")["value"] == [10, 17.5, round(8500 / 450, 4)]
    assert lines_of(panel, "vwap:anchor=day")["value"] == [10, 20, 30]


def test_pivots_come_from_the_period_before() -> None:
    # 30 and 31 January 2024, then 1 February. January: high 120, low 90, close 105.
    rows: list[Row] = [(100, 120, 95, 110, 1), (110, 115, 90, 105, 1), (105, 106, 104, 105, 1)]
    panel = flat_panel(rows, "2024-01-30")
    levels = {name: values[2] for name, values in lines_of(panel, "pivots").items()}
    assert levels == {
        **{"pivot": 105, "r1": 120, "r2": 135, "r3": 150},
        **{"s1": 90, "s2": 75, "s3": 60},
    }
    assert lines_of(panel, "pivots")["pivot"][:2] == [None, None]
    fibonacci = lines_of(panel, "pivots:method=fibonacci")
    assert (fibonacci["r1"][2], fibonacci["s2"][2]) == (116.46, 86.46)
    by_day = lines_of(panel, "pivots:period=day")
    assert by_day["pivot"] == [None, round(325 / 3, 4), round(310 / 3, 4)]


def test_weekly_and_monthly_bars() -> None:
    # Thursday 1 February 2024 to Tuesday 6 February.
    rows: list[Row] = [(1, 5, 1, 2, 10), (2, 9, 2, 3, 20), (3, 4, 3, 4, 30), (4, 8, 2, 7, 40)]
    bars = read_bars(PanelProvider(flat_panel(rows, "2024-02-01")), ["A"], "1w")
    assert bars.days[:, 0].tolist() == [date(2024, 2, 1), date(2024, 2, 5)]
    assert [getattr(bars, f)[:, 0].tolist() for f in FIELDS] == [
        *([1, 3], [9, 8], [1, 2], [3, 7], [30, 70])
    ]
    months = read_bars(PanelProvider(flat_panel(rows, "2024-02-01")), ["A"], "1mo")
    assert (months.open.tolist(), months.close.tolist()) == ([[1]], [[7]])


def test_prices_that_never_move() -> None:
    panel = flat_panel([(50, 50, 50, 50, 10)] * 120, "2024-01-01")
    newest = {
        name: {line: values[-1] for line, values in lines_of(panel, name).items()}
        for name in CATALOGUE
    }
    assert newest["rsi"] == {"value": 50} and newest["mfi"] == {"value": 50}
    assert newest["stochastic"] == {"k": 50, "d": 50} and newest["cci"] == {"value": 0}
    assert newest["bollinger"]["percent_b"] is None and newest["bollinger"]["width"] == 0
    assert newest["adx"] == {"adx": 0, "plus_di": 0, "minus_di": 0}


def test_days_decides_what_is_shown_and_not_the_values(provider: PanelProvider) -> None:
    specs = parse_many(["ema:length=50"])
    long = indicator_series(provider, "S0", specs, interval="1d", days=3000)
    short = indicator_series(provider, "S0", specs, interval="1d", days=10)
    assert 0 < len(short.times) < 12
    assert short.times == long.times[-len(short.times) :]
    values = [s.indicators[0].lines["value"] for s in (short, long)]
    assert values[0] == values[1][-len(values[0]) :]


def test_intraday_vwap_and_pivots() -> None:
    daily = flat_panel([(100, 120, 90, 105, 1)] * 2, "2024-01-01")  # the last is 2 January
    start = datetime(2024, 1, 3, 3, 45, tzinfo=UTC)
    rows = [
        {"time": start + timedelta(minutes=5 * i), "open": p, "high": p, "low": p, "close": p}
        | {"volume": v}
        for i, (p, v) in enumerate([(100.0, 10), (110.0, 30)])
    ]
    provider = PanelProvider(daily)
    specs = parse_many(["vwap", "pivots", "sma:length=2"])

    def series(rows: list[Any]) -> Any:
        return intraday_series(
            *(provider, "A", specs),
            interval="5m",
            rows=rows,
            days=[date(2024, 1, 3)] * len(rows),
            meta=provider.meta(),
        )

    got = series(rows)
    assert got.times == [row["time"] for row in rows]
    vwap, pivots, average = (one.lines for one in got.indicators)
    assert vwap["value"] == [100, 107.5] and average["value"] == [None, 105]
    assert pivots["pivot"] == [105, 105]
    # Before the first trade every line is there, without values.
    empty = series([])
    assert empty.times == [] and empty.indicators[1].lines["r1"] == []


def test_writing_an_indicator() -> None:
    assert parse("macd").text == "macd"
    assert parse("macd.signal:slow=30,fast=12").text == "macd.signal:slow=30"
    assert parse(" bollinger:deviations=2.5 ").text == "bollinger:deviations=2.5"
    assert parse_many(["rsi", "rsi:length=14"]) == [parse("rsi")]
    for spec in map(parse, CATALOGUE):
        assert parse(spec.text) == spec


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("nope", "There is no indicator nope"),
        ("rsi.signal", "has no line signal"),
        ("rsi:lenght=3", "has no setting lenght"),
        ("rsi:length=3,length=4", "got length twice"),
        ("rsi:length=0", "whole number from 1 to 500"),
        ("rsi:length=2.5", "whole number from 1 to 500"),
        ("supertrend:factor=21", "number from 0.1 to 20"),
        ("rsi:source=moon", "one of close, open"),
        ("RSI(14)", "Write an indicator as"),
    ],
)
def test_mistakes_are_explained(text: str, says: str) -> None:
    with pytest.raises(ToolInputError, match=re.escape(says)):
        parse(text)


def test_filters_and_columns_that_make_no_sense() -> None:
    for text in ("rsi<30", "rsi < 30 or", "rsi = 30", "1 < 2", "rsi < moon"):
        with pytest.raises(ToolInputError):
            parse_filters([text])
    with pytest.raises(ToolInputError):
        parse_columns(["5"])
    with pytest.raises(ToolInputError):
        parse_many(["macd.signal"])


def test_scan() -> None:
    nan = NAN
    provider = FrameProvider(
        frame(
            {
                "UP": [10, 10, 10, 13],  # crosses its average of 3
                "ABOVE": [10, 11, 12, 13],  # was over it already
                "DOWN": [10, 10, 10, 7],
                "GONE": [10, 10, 13, nan],  # no price in the newest session
                "NEW": [nan, nan, nan, 13],  # no average yet
            }
        )
    )

    def found(*filters: str, **more: Any) -> list[str]:
        data = scan(provider, parse_filters(filters), interval="1d", limit=10, **more)
        assert data.meta.issues == ["1 stocks without a price in the newest session are left out."]
        return [row.symbol for row in data.rows]

    assert found("close crosses_above sma:length=3") == ["UP"]
    assert found("close crosses_below sma:length=3") == ["DOWN"]
    assert found("close > sma:length=3") == ["UP", "ABOVE"]
    assert found("close >= 13", "sma:length=3 <= 11") == ["UP"]
    data = scan(
        provider,
        parse_filters(["close > 5"]),
        columns=parse_columns(["sma:length=3"]),
        interval="1d",
        limit=2,
        offset=1,
    )
    assert (data.columns, data.total) == (["sma:length=3", "close"], 4)
    assert [(r.symbol, r.values) for r in data.rows] == [("ABOVE", [12, 13]), ("DOWN", [9, 7])]


def test_two_thousand_stocks_are_scanned_together() -> None:
    """Generous, to catch a loop over the stocks and not small drift."""
    provider = PanelProvider(random_panel(sessions=750, stocks=2000))
    filters = parse_filters(["rsi < 60", "close > ema:length=50", "supertrend.trend > 0"])
    started = time.perf_counter()
    data = scan(provider, filters, interval="1d", limit=50)
    took = time.perf_counter() - started
    print({"scan of 2000 stocks, seconds": round(took, 2)})
    assert data.total > 0
    assert took < 10


def test_bars_have_one_shape(provider: PanelProvider) -> None:
    bars: Bars = read_bars(provider, ["S1", "S2"], "1w")
    shapes = {getattr(bars, name).shape for name in (*FIELDS, "days")}
    assert len(shapes) == 1
