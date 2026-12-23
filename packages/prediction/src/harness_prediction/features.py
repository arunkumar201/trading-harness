"""The feature registry. Every feature uses only the current and earlier bars.

``FEATURES`` holds each feature once, with a version. Training (``build_features``) and a question
about one moment (``compute``) run the same formulas.

The candle, trend and volume formulas follow a small part of Alpha158 in Microsoft Qlib (MIT),
rewritten for pandas. See THIRD_PARTY_NOTICES.md. The market and rank features are our own.
"""

from __future__ import annotations

import hashlib
import inspect
import sys
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from functools import cached_property, partial
from typing import Literal

import numpy as np
import pandas as pd

from .data import MarketData

MIN_HISTORY = 60
_EPS = 1e-12
_RANKED = ("ret_5", "ret_20", "ret_60", "vol_20", "turnover_20", "rsv_20", "volume_ratio_20")
# Columns carried beside the features for ranking and reports. The model never sees them.
CONTEXT_COLUMNS = ("close", "median_turnover", "daily_volatility", "regime")


class LookaheadError(AssertionError):
    """A feature changed when future data changed."""


@dataclass(frozen=True)
class FeatureSpec:
    """One registered feature. Raise ``version`` whenever the formula gives other values."""

    name: str
    version: int
    lookback: int
    """Bars it needs, the current one included. With fewer it is not available."""
    inputs: tuple[str, ...]
    """The bar columns it reads."""
    formula: Callable[[FeatureInputs], pd.Series]
    """One value for each row of ``FeatureInputs.bars``."""
    scope: Literal["stock", "market"] = "stock"
    """Whose bars ``lookback`` counts: the stock's own, or the sessions of the whole market."""

    @property
    def key(self) -> str:
        return f"{self.name}@{self.version}"


class FeatureInputs:
    """The bars, and the steps that formulas share. Everything runs per stock, oldest first."""

    def __init__(self, data: MarketData) -> None:
        self.data = data
        self.bars = data.bars
        self._stock = self.bars["instrument_id"]
        self._values: dict[str, pd.Series] = {}

    def __getitem__(self, column: str) -> pd.Series:
        return self.bars[column]

    def roll(self, values: pd.Series, window: int, how: str) -> pd.Series:
        grouped = values.groupby(self._stock, sort=False).rolling(window, min_periods=window)
        return getattr(grouped, how)().reset_index(level=0, drop=True)  # type: ignore[no-any-return]

    def back(self, values: pd.Series, n: int) -> pd.Series:
        return values.groupby(self._stock, sort=False).shift(n)

    def wide(self, column: str) -> pd.DataFrame:
        """Sessions down, stocks across. NaN where a stock did not trade."""
        return self.bars.pivot(index="session", columns="instrument_id", values=column)

    def from_wide(self, values: pd.DataFrame) -> pd.Series:
        rows = values.index.get_indexer(pd.DatetimeIndex(self.bars["session"]))
        columns = values.columns.get_indexer(pd.Index(self._stock))
        return pd.Series(values.to_numpy(dtype="float64")[rows, columns], index=self.bars.index)

    @cached_property
    def daily_return(self) -> pd.Series:
        return self["close"] / self.back(self["close"], 1) - 1

    @cached_property
    def history(self) -> pd.Series:
        """How many bars the stock has, this one included."""
        return self.bars.groupby("instrument_id", sort=False).cumcount() + 1

    @cached_property
    def member(self) -> pd.Series:
        return pd.Series(self.data.membership(self.bars), index=self.bars.index)

    @cached_property
    def _session_number(self) -> pd.Series:
        return self.bars["session"].rank(method="dense")

    def over_members(self, values: pd.Series, how: str) -> pd.Series:
        """One number per session from the members that have a value."""
        kept = values[self.member]
        return getattr(kept.groupby(self.bars["session"], sort=True), how)()  # type: ignore[no-any-return]

    def value(self, spec: FeatureSpec) -> pd.Series:
        """The feature on every row, or NaN where it is not available. Never a stand-in number."""
        if spec.key not in self._values:
            values = spec.formula(self).astype("float64").replace([np.inf, -np.inf], np.nan)
            seen = self.history if spec.scope == "stock" else self._session_number
            self._values[spec.key] = values.where(seen >= spec.lookback)
        return self._values[spec.key]


def _span(x: FeatureInputs) -> pd.Series:
    return x["high"] - x["low"] + _EPS


def _turnover(x: FeatureInputs) -> pd.Series:
    return x["close"] * x["volume"]


def _candle_upper(x: FeatureInputs) -> pd.Series:
    return (x["high"] - x.bars[["open", "close"]].max(axis=1)) / _span(x)


def _candle_lower(x: FeatureInputs) -> pd.Series:
    return (x.bars[["open", "close"]].min(axis=1) - x["low"]) / _span(x)


def _change(x: FeatureInputs, n: int, skip: int = 0) -> pd.Series:
    return x.back(x["close"], skip) / x.back(x["close"], n) - 1


def _from_average(x: FeatureInputs, n: int) -> pd.Series:
    return x.roll(x["close"], n, "mean") / x["close"] - 1


def _volatility(x: FeatureInputs, n: int) -> pd.Series:
    return x.roll(x.daily_return, n, "std")


def _position(x: FeatureInputs, n: int) -> pd.Series:
    highest, lowest = x.roll(x["high"], n, "max"), x.roll(x["low"], n, "min")
    return (x["close"] - lowest) / (highest - lowest + _EPS)


def _from_high(x: FeatureInputs, n: int) -> pd.Series:
    return x["close"] / x.roll(x["high"], n, "max") - 1


def _up_share(x: FeatureInputs, n: int) -> pd.Series:
    gain, move = x.daily_return.clip(lower=0), x.daily_return.abs()
    return x.roll(gain, n, "sum") / (x.roll(move, n, "sum") + _EPS)


def _volume_ratio(x: FeatureInputs, n: int) -> pd.Series:
    ratio = (x["volume"] + 1) / (x.roll(x["volume"], n, "mean") + 1)
    return ratio.transform(np.log)


def _range_volatility(x: FeatureInputs, n: int) -> pd.Series:
    squared = (x["high"] / x["low"]).transform(np.log) ** 2
    return x.roll(squared, n, "mean") ** 0.5


def _illiquidity(x: FeatureInputs, n: int) -> pd.Series:
    move = x.daily_return.abs() / (_turnover(x) + 1)
    return (x.roll(move, n, "mean") * 1e9).transform(np.log1p)


def _usual_turnover(x: FeatureInputs, n: int) -> pd.Series:
    return x.roll(_turnover(x), n, "median").transform(np.log1p)


def _market_return(x: FeatureInputs) -> pd.Series:
    """The average member's daily return, one per session. NaN when no member has one."""
    return x.over_members(x.daily_return, "mean")


def _market_change(x: FeatureInputs, n: int) -> pd.Series:
    grown = _market_return(x).transform(np.log1p).rolling(n).sum()
    return x["session"].map(grown.transform(np.expm1))


def _market_volatility(x: FeatureInputs, n: int) -> pd.Series:
    return x["session"].map(_market_return(x).rolling(n).std())


def _breadth(x: FeatureInputs) -> pd.Series:
    """The share of members in the upper half of their 20-session range."""
    position = x.value(FEATURES["rsv_20"])
    upper = (position > 0.5).astype("float64").where(position.notna())
    return x["session"].map(x.over_members(upper, "mean"))


def _rank(x: FeatureInputs, name: str) -> pd.Series:
    """Place among the session's members with a full history. The highest gets 0.5."""
    values = x.value(FEATURES[name]).where(x.member & (x.history > MIN_HISTORY))
    return values.groupby(x["session"], sort=False).rank(pct=True) - 0.5


def _specs() -> Iterator[FeatureSpec]:
    """Every price input is a ratio, so the adjustment scale cancels."""
    c, cv, hlc = ("close",), ("close", "volume"), ("high", "low", "close")
    ohlc = ("open", *hlc)
    yield FeatureSpec(
        "candle_body", 1, 1, ("open", "close"), lambda x: (x["close"] - x["open"]) / x["open"]
    )
    yield FeatureSpec(
        "candle_range", 1, 1, ("open", "high", "low"), lambda x: (x["high"] - x["low"]) / x["open"]
    )
    yield FeatureSpec("candle_upper", 1, 1, ohlc, _candle_upper)
    yield FeatureSpec("candle_lower", 1, 1, ohlc, _candle_lower)
    yield FeatureSpec(
        "candle_shift", 1, 1, hlc, lambda x: (2 * x["close"] - x["high"] - x["low"]) / _span(x)
    )
    yield FeatureSpec(
        "gap", 1, 2, ("open", "close"), lambda x: x["open"] / x.back(x["close"], 1) - 1
    )
    yield FeatureSpec("ret_1", 1, 2, c, lambda x: x.daily_return)
    for n in (5, 10, 20, 60):
        yield FeatureSpec(f"ret_{n}", 1, n + 1, c, partial(_change, n=n))
        yield FeatureSpec(f"ma_{n}", 1, n, c, partial(_from_average, n=n))
        yield FeatureSpec(f"vol_{n}", 1, n + 1, c, partial(_volatility, n=n))
        yield FeatureSpec(f"rsv_{n}", 1, n, hlc, partial(_position, n=n))
        yield FeatureSpec(f"from_high_{n}", 1, n, ("high", "close"), partial(_from_high, n=n))
    for n in (5, 20):
        yield FeatureSpec(f"up_share_{n}", 1, n + 1, c, partial(_up_share, n=n))
        yield FeatureSpec(f"volume_ratio_{n}", 1, n, ("volume",), partial(_volume_ratio, n=n))
    yield FeatureSpec("momentum_60_5", 1, 61, c, partial(_change, n=60, skip=5))
    yield FeatureSpec("momentum_252_21", 1, 253, c, partial(_change, n=252, skip=21))
    yield FeatureSpec("range_vol_20", 1, 20, ("high", "low"), partial(_range_volatility, n=20))
    yield FeatureSpec("illiquidity_20", 1, 21, cv, partial(_illiquidity, n=20))
    yield FeatureSpec("turnover_20", 1, 20, cv, partial(_usual_turnover, n=20))
    for n in (5, 20):
        yield FeatureSpec(f"market_ret_{n}", 1, n + 1, c, partial(_market_change, n=n), "market")
    yield FeatureSpec("market_vol_20", 1, 21, c, partial(_market_volatility, n=20), "market")
    yield FeatureSpec("market_breadth", 1, 20, hlc, _breadth, "market")


FEATURES: dict[str, FeatureSpec] = {spec.name: spec for spec in _specs()}
FEATURES |= {
    f"rank_{name}": FeatureSpec(
        f"rank_{name}", 1, MIN_HISTORY + 1, FEATURES[name].inputs, partial(_rank, name=name)
    )
    for name in _RANKED
}


def _regime(x: FeatureInputs) -> pd.Series:
    """One word per session: is the market up or down, and calm or volatile."""
    market = _market_return(x).fillna(0.0)
    level = (1 + market).cumprod()
    volatility = market.rolling(20).std()
    trend = level / level.rolling(100, min_periods=60).mean() - 1
    usual = volatility.expanding(60).median()
    direction = np.where(trend >= 0, "up", "down")
    mood = np.where(volatility > usual, "volatile", "calm")
    known = trend.notna() & usual.notna()
    names = np.where(known, np.char.add(np.char.add(direction, "_"), mood), "unknown")
    return x["session"].map(pd.Series(names, index=market.index))


def build_features(data: MarketData, specs: Iterable[FeatureSpec] | None = None) -> pd.DataFrame:
    """One row per member stock and session with enough history.

    Columns: instrument_id, session, the features, then CONTEXT_COLUMNS. A value that is not
    available is NaN.
    """
    chosen = tuple(FEATURES.values() if specs is None else specs)
    x = FeatureInputs(data)
    frame = pd.DataFrame(
        {
            "instrument_id": x["instrument_id"],
            "session": x["session"],
            **{spec.name: x.value(spec) for spec in chosen},
            "close": x["close"],
            "median_turnover": x.roll(_turnover(x), 20, "median"),
            "daily_volatility": x.value(FEATURES["vol_20"]),
            "regime": _regime(x),
        }
    )
    frame = frame[x.member & (x.history > MIN_HISTORY)]
    return frame.sort_values(["session", "instrument_id"], ignore_index=True)


def compute(spec: FeatureSpec, data: MarketData) -> pd.Series:
    """One feature for every member on the newest session of ``data``.

    A stock with too little history, or without a trade on that session, gets ``<NA>``: not
    available. It is never left out and never zero. For a past moment pass ``data.truncated(day)``,
    or the ``MarketData`` that ``as_of.market_data`` makes from an ``AsOfView``.
    """
    x = FeatureInputs(data)
    newest = data.sessions[-1]
    values = x.value(spec)[x["session"] == newest]
    values.index = pd.Index(x["instrument_id"][values.index])
    names = sorted(data.members["instrument_id"].unique())
    keys = pd.DataFrame({"instrument_id": names, "session": newest})
    listed = pd.Index(keys.loc[data.membership(keys), "instrument_id"], name="instrument_id")
    # The nullable type, so that a missing value stays missing in sums and comparisons.
    return values.reindex(listed).astype("Float64").rename(spec.key)


def feature_set_version(specs: Iterable[FeatureSpec]) -> str:
    """Changes when a feature is added, removed or gets a new version. The order is ignored."""
    keys = sorted(spec.key for spec in specs)
    return hashlib.sha256("\n".join(keys).encode()).hexdigest()[:16]


def feature_names(frame: pd.DataFrame) -> tuple[str, ...]:
    skip = {"instrument_id", "session", *CONTEXT_COLUMNS}
    return tuple(c for c in frame.columns if c not in skip)


def feature_fingerprint() -> str:
    """Changes whenever this file changes, so a model knows which feature code it was built on."""
    return hashlib.sha256(inspect.getsource(sys.modules[__name__]).encode()).hexdigest()


def assert_no_lookahead(
    data: MarketData,
    full: pd.DataFrame | None = None,
    *,
    checkpoints: int = 4,
    build: object = None,
) -> None:
    """Rebuild features from data cut at several sessions and compare with the full build.

    If any value at the cut session differs, some feature used data from after that session.
    """
    builder = build if callable(build) else build_features
    whole = builder(data) if full is None else full
    sessions = np.sort(whole["session"].unique())
    picks = np.unique(np.linspace(0, len(sessions) - 1, checkpoints + 1).astype(int)[:-1])
    for session in sessions[picks]:
        cut = builder(data.truncated(pd.Timestamp(session).date()))
        now = cut[cut["session"] == session].reset_index(drop=True)
        then = whole[whole["session"] == session].reset_index(drop=True)
        try:
            pd.testing.assert_frame_equal(now, then, rtol=1e-6, atol=1e-9)
        except AssertionError as error:
            day = pd.Timestamp(session).date()
            raise LookaheadError(
                f"look-ahead in {_leaking(now, then)}: values on {day} change when later bars "
                f"are removed: {error}"
            ) from error


def _leaking(cut: pd.DataFrame, whole: pd.DataFrame) -> str:
    """Which part of the features used later data."""
    if list(cut["instrument_id"]) != list(whole["instrument_id"]):
        return "which stocks are listed"
    names = []
    for name in whole.columns.union(cut.columns, sort=False):
        try:
            pd.testing.assert_series_equal(cut[name], whole[name], rtol=1e-6, atol=1e-9)
        except (AssertionError, KeyError):
            names.append(str(name))
    return ", ".join(names) or "the column order"
