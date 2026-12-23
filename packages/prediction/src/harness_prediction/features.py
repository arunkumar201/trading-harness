"""Features that use only the current and earlier bars.

The candle, trend and volume formulas follow a small part of Alpha158 in Microsoft Qlib (MIT),
rewritten for pandas. See THIRD_PARTY_NOTICES.md. The market and rank features are our own.
"""

from __future__ import annotations

import hashlib
import inspect
import sys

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


def _stock_features(bars: pd.DataFrame) -> pd.DataFrame:
    """Features of single stocks. Every price input is a ratio, so adjustment scale cancels."""
    o, h, low, c, v = (bars[x] for x in ("open", "high", "low", "close", "volume"))
    stock = bars["instrument_id"]
    span = h - low + _EPS
    top, bottom = np.maximum(o, c), np.minimum(o, c)

    def roll(values: pd.Series, window: int, how: str) -> pd.Series:
        grouped = values.groupby(stock, sort=False).rolling(window, min_periods=window)
        return getattr(grouped, how)().reset_index(level=0, drop=True)  # type: ignore[no-any-return]

    def back(values: pd.Series, n: int) -> pd.Series:
        return values.groupby(stock, sort=False).shift(n)

    ret = c / back(c, 1) - 1
    turnover = c * v
    out: dict[str, pd.Series] = {
        "candle_body": (c - o) / o,
        "candle_range": (h - low) / o,
        "candle_upper": (h - top) / span,
        "candle_lower": (bottom - low) / span,
        "candle_shift": (2 * c - h - low) / span,
        "gap": o / back(c, 1) - 1,
        "ret_1": ret,
    }
    for n in (5, 10, 20, 60):
        out[f"ret_{n}"] = c / back(c, n) - 1
        out[f"ma_{n}"] = roll(c, n, "mean") / c - 1
        out[f"vol_{n}"] = roll(ret, n, "std")
        highest, lowest = roll(h, n, "max"), roll(low, n, "min")
        out[f"rsv_{n}"] = (c - lowest) / (highest - lowest + _EPS)
        out[f"from_high_{n}"] = c / highest - 1
    gain, move = ret.clip(lower=0), ret.abs()
    for n in (5, 20):
        out[f"up_share_{n}"] = roll(gain, n, "sum") / (roll(move, n, "sum") + _EPS)
        out[f"volume_ratio_{n}"] = np.log((v + 1) / (roll(v, n, "mean") + 1))
    out["momentum_60_5"] = back(c, 5) / back(c, 60) - 1
    out["range_vol_20"] = roll(np.log(h / low) ** 2, 20, "mean") ** 0.5
    out["illiquidity_20"] = np.log1p(roll(move / (turnover + 1), 20, "mean") * 1e9)
    median_turnover = roll(turnover, 20, "median")
    out["turnover_20"] = np.log1p(median_turnover)
    frame = pd.DataFrame(out)
    frame["close"] = c
    frame["median_turnover"] = median_turnover
    frame["daily_volatility"] = out["vol_20"]
    frame["_history"] = bars.groupby("instrument_id", sort=False).cumcount() + 1
    return frame


def _market_features(frame: pd.DataFrame) -> pd.DataFrame:
    """One row per session: how the whole universe did up to that session."""
    by_session = frame.groupby("session", sort=True)
    market = by_session["ret_1"].mean().fillna(0.0)
    level = (1 + market).cumprod()
    out = pd.DataFrame(
        {
            "market_ret_5": level / level.shift(5) - 1,
            "market_ret_20": level / level.shift(20) - 1,
            "market_vol_20": market.rolling(20).std(),
            "market_breadth": by_session["rsv_20"].apply(lambda x: float((x > 0.5).mean())),
        }
    )
    trend = level / level.rolling(100, min_periods=60).mean() - 1
    usual = out["market_vol_20"].expanding(60).median()
    direction = np.where(trend >= 0, "up", "down")
    mood = np.where(out["market_vol_20"] > usual, "volatile", "calm")
    known = trend.notna() & usual.notna()
    out["regime"] = np.where(known, np.char.add(np.char.add(direction, "_"), mood), "unknown")
    return out


def build_features(data: MarketData) -> pd.DataFrame:
    """One row per member stock and session with enough history.

    Columns: instrument_id, session, the features, then CONTEXT_COLUMNS.
    """
    bars = data.bars
    frame = _stock_features(bars)
    frame.insert(0, "session", bars["session"])
    frame.insert(0, "instrument_id", bars["instrument_id"])
    frame = frame[data.membership(bars)]
    frame = frame.join(_market_features(frame), on="session")
    frame = frame[frame["_history"] > MIN_HISTORY].drop(columns="_history")
    by_session = frame.groupby("session", sort=False)
    for name in _RANKED:
        frame[f"rank_{name}"] = by_session[name].rank(pct=True) - 0.5
    names = [c for c in frame.columns if c not in ("instrument_id", "session", *CONTEXT_COLUMNS)]
    frame[names] = frame[names].replace([np.inf, -np.inf], np.nan)
    ordered = ["instrument_id", "session", *names, *CONTEXT_COLUMNS]
    return frame[ordered].sort_values(["session", "instrument_id"], ignore_index=True)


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
