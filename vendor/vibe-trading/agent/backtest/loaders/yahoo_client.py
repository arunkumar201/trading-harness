"""Yahoo Finance public chart client, for NSE and BSE symbols.

The endpoint needs no key and rate-limits by source IP, so every request goes
through :mod:`backtest.loaders._http`. Yahoo carries ``.NS``, ``.BO`` and India
index symbols (``^NSEI``) as they are, so no symbol mapping is needed.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from src.utils.numeric import optional_float
from backtest.loaders._http import resolve_min_interval, throttled_get_json

# All chart calls share one throttle/session bucket.
HOST_KEY = "yahoo"
_CHART_BASE = "https://query1.finance.yahoo.com/v8/finance/chart"
_MIN_INTERVAL_ENV = "VIBE_TRADING_YAHOO_MIN_INTERVAL"
_DEFAULT_MIN_INTERVAL_S = 0.6

# The columns Yahoo packs into indicators.quote[0], in our output field order.
_QUOTE_FIELDS = ("open", "high", "low", "close", "volume")


def _min_interval() -> float:
    """Resolve the per-call minimum spacing, honoring the env override."""
    return resolve_min_interval(_MIN_INTERVAL_ENV, _DEFAULT_MIN_INTERVAL_S)


def get_chart(
    symbol: str, *, interval: str = "1d", period1: int, period2: int
) -> Tuple[List[Dict[str, Any]], str]:
    """Fetch OHLCV bars from the v8 chart endpoint.

    Args:
        symbol: ``.NS`` / ``.BO`` stock or India index symbol.
        interval: Bar size accepted by Yahoo (``1d``, ``1h``, ``5m``, ...).
        period1: Inclusive start as epoch seconds.
        period2: Exclusive end as epoch seconds.

    Returns:
        ``(rows, currency)``: ascending ``{trade_date, open, high, low, close,
        volume}`` dicts and the quote currency the chart meta declares.

    Raises:
        requests.RequestException: On a network/HTTP failure.
        ValueError: Yahoo reports an error for the symbol.
    """
    # events=div,splits makes Yahoo return the adjclose series next to the quotes.
    params = {"interval": interval, "events": "div,splits",
              "period1": int(period1), "period2": int(period2)}
    payload = throttled_get_json(
        f"{_CHART_BASE}/{symbol}",
        host_key=HOST_KEY,
        min_interval=_min_interval(),
        params=params,
    )
    return _parse_chart(payload, symbol)


def _parse_chart(payload: Any, symbol: str) -> Tuple[List[Dict[str, Any]], str]:
    """Convert a v8 chart payload into ascending OHLCV row dicts and a currency."""
    chart = (payload or {}).get("chart") or {}
    error = chart.get("error")
    if error:
        description = error.get("description") if isinstance(error, dict) else error
        raise ValueError(f"Yahoo chart error for {symbol}: {description}")

    results = chart.get("result") or []
    if not results:
        return [], ""
    result = results[0] or {}
    currency = (result.get("meta") or {}).get("currency") or ""

    timestamps = result.get("timestamp") or []
    quotes = (((result.get("indicators") or {}).get("quote")) or [{}])[0] or {}
    # Yahoo's quote series is ALREADY split-adjusted -- measured 2026-08-31,
    # AAPL 2020-01-02 comes back as 75.0875 == 300.35 / 4, and the 4:1 split
    # was 2020-08-31. What it does NOT carry is the dividend adjustment, so
    # every ex-dividend gap books as a fake loss. adjclose/close is therefore
    # the dividend factor alone (0.9625 for that bar); applying it to OHLC
    # brings this source to the same qfq caliber as eastmoney/tencent.
    # Volume stays raw, matching those loaders.
    adjclose_series = (
        (((result.get("indicators") or {}).get("adjclose")) or [{}])[0] or {}
    ).get("adjclose")

    rows: List[Dict[str, Any]] = []
    for index, ts in enumerate(timestamps):
        values = {field: _at(quotes.get(field), index) for field in _QUOTE_FIELDS}
        # A non-trading slot leaves OHLC null; skip rather than emit a NaN bar.
        if any(values[field] is None for field in ("open", "high", "low", "close")):
            continue
        ratio = _adjust_ratio(_at(adjclose_series, index), values["close"])
        row: Dict[str, Any] = {"trade_date": ts}
        for field in _QUOTE_FIELDS:
            value = optional_float(values[field])
            if value is not None and field != "volume" and ratio is not None:
                value *= ratio
            row[field] = value
        rows.append(row)
    return rows, currency


def _at(series: Any, index: int) -> Any:
    """Return ``series[index]`` when in range, else ``None``."""
    if isinstance(series, list) and 0 <= index < len(series):
        return series[index]
    return None


def _adjust_ratio(adj_close: Any, raw_close: Any) -> Optional[float]:
    """Return adjclose/close when both are usable, else ``None`` (keep raw).

    A ratio that is missing, non-numeric, or wildly off (a bad tick, not a
    corporate action) must not corrupt the bar; raw is the safer fallback.
    """
    adj = optional_float(adj_close)
    raw = optional_float(raw_close)
    if adj is None or raw is None or raw <= 0 or adj <= 0:
        return None
    ratio = adj / raw
    if not 0.01 <= ratio <= 100:
        return None
    return ratio
