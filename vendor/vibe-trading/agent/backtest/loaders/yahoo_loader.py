"""Yahoo Finance loader for NSE and BSE: free, no-auth OHLCV via direct HTTP.

Wraps :mod:`backtest.loaders.yahoo_client` (the public v8 chart endpoint). Takes
``.NS`` / ``.BO`` stocks and the main India indices; any other symbol is skipped
without a request.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Dict, List, Optional

import pandas as pd

from backtest.loaders import yahoo_client
from backtest.loaders.base import (
    cached_loader_fetch,
    acquisition_error_kind,
    is_intraday_interval,
    label_intraday_bars,
    normalize_declared_quote_currency,
    validate_date_range,
)

logger = logging.getLogger(__name__)

_OHLCV_COLUMNS = ("open", "high", "low", "close", "volume")
_INDIA_INDICES = frozenset({"^NSEI", "^NSEBANK", "^BSESN"})

# Project interval -> Yahoo chart interval. Unmapped intervals fall back to
# lowercasing so an explicit ``5m``/``1h`` still reaches Yahoo unchanged.
_INTERVAL_MAP = {
    "1D": "1d",
    "1H": "1h",
    # Yahoo chart has no 4h bar; fetch hourly bars and aggregate like yfinance.
    "4H": "1h",
    "1W": "1wk",
    "1M": "1mo",
}


def is_nse_or_bse(code: str) -> bool:
    """Return whether *code* is an NSE or BSE stock or a main India index."""
    upper = code.strip().upper()
    return upper in _INDIA_INDICES or upper.endswith((".NS", ".BO"))


def _to_yahoo_interval(interval: str) -> str:
    """Map a project interval string to Yahoo's chart interval string.

    Args:
        interval: Backtest interval such as ``1D`` or ``1H``.

    Returns:
        Yahoo-compatible interval string (e.g. ``1d``).
    """
    normalized = str(interval or "1D").strip()
    if not normalized:
        return "1d"
    # Bare trailing ``m`` is minutes; do not uppercase into monthly ``1M`` → ``1mo``.
    if normalized.endswith("m") and not normalized.endswith("M"):
        return normalized.lower()
    return _INTERVAL_MAP.get(normalized.upper(), normalized.lower())


def _epoch_seconds(date_str: str) -> int:
    """Convert a ``YYYY-MM-DD`` date to UTC midnight epoch seconds.

    Computed from the parsed calendar date (not ``time.time()``) so the window
    is reproducible and independent of wall-clock fetch time.

    Args:
        date_str: Date string in ``YYYY-MM-DD`` form.

    Returns:
        Epoch seconds for that date's UTC midnight.
    """
    day = pd.Timestamp(date_str).normalize().date()
    moment = dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc)
    return int(moment.timestamp())


def _rows_to_frame(
    rows: List[dict],
    start_date: str,
    end_date: str,
    interval: str = "1D",
) -> pd.DataFrame:
    """Build the OHLCV frame from chart rows, clipped to the inclusive window.

    For daily-and-coarser intervals the DatetimeIndex is normalized to midnight
    so the dates line up with other daily bars. Minute/hour bars go through
    :func:`label_intraday_bars`, clipped to the window's local days.

    Args:
        rows: Ascending ``{trade_date(epoch s), open, high, low, close, volume}``
            dicts from :func:`yahoo_client.get_chart`.
        start_date: Inclusive window start (``YYYY-MM-DD``).
        end_date: Inclusive window end (``YYYY-MM-DD``).
        interval: Backtest interval such as ``1D`` or ``1H``; selects whether the
            index is normalized to midnight.

    Returns:
        DataFrame indexed by ``trade_date`` with float OHLCV columns: naive
        session dates for daily bars, an exchange-zone index for intraday ones;
        an empty frame when no row carries usable OHLC.
    """
    if not rows:
        return pd.DataFrame()

    intraday = is_intraday_interval(interval)
    frame = pd.DataFrame(rows)
    index = pd.to_datetime(frame["trade_date"], unit="s", utc=True)
    if not intraday:
        index = index.dt.tz_convert(None).dt.normalize()
    frame = frame.drop(columns=["trade_date"])
    frame.index = pd.DatetimeIndex(index)
    frame.index.name = "trade_date"

    for column in _OHLCV_COLUMNS:
        if column not in frame.columns:
            frame[column] = pd.NA

    frame = frame.loc[:, list(_OHLCV_COLUMNS)].apply(pd.to_numeric, errors="coerce")
    frame["volume"] = frame["volume"].fillna(0.0)
    frame = frame.dropna(subset=["open", "high", "low", "close"])

    if intraday:
        return label_intraday_bars(
            frame.astype(float).sort_index(),
            interval=interval,
            start_date=start_date,
            end_date=end_date,
        )
    lower = pd.Timestamp(start_date).normalize()
    upper = pd.Timestamp(end_date).normalize() + pd.Timedelta(days=1)
    frame = frame[(frame.index >= lower) & (frame.index < upper)]
    frame = frame.astype(float).sort_index()
    frame.attrs.update(timezone="UTC", timestamp_basis="session_date")
    return frame


class DataLoader:
    """Yahoo Finance NSE / BSE OHLCV loader (free, direct HTTP, no auth)."""

    name = "yahoo"
    markets = {"india_equity"}
    requires_auth = False

    def is_available(self) -> bool:
        """Always available — uses the throttled public HTTP client."""
        return True

    def __init__(self) -> None:
        """Initialize the loader (no credentials needed for public data)."""
        pass

    def fetch(
        self,
        codes: List[str],
        start_date: str,
        end_date: str,
        *,
        interval: str = "1D",
        fields: Optional[List[str]] = None,
    ) -> Dict[str, pd.DataFrame]:
        """Fetch OHLCV history keyed by the original project symbols.

        Args:
            codes: Symbols such as ``INFY.NS``, ``500325.BO`` or ``^NSEI``.
            start_date: Inclusive start date (``YYYY-MM-DD``).
            end_date: Inclusive end date (``YYYY-MM-DD``).
            interval: Backtest interval such as ``1D`` or ``1H``.
            fields: Ignored; included for interface compatibility.

        Returns:
            Mapping of input symbol to a normalized OHLCV DataFrame. A symbol
            that fails or returns no data is omitted; one failure never aborts
            the batch.
        """
        del fields
        if not codes:
            return {}
        validate_date_range(start_date, end_date)

        self.fetch_errors = {}
        result: Dict[str, pd.DataFrame] = {}
        for code in codes:
            try:
                df = cached_loader_fetch(
                    source=self.name,
                    symbol=code,
                    timeframe=interval,
                    start_date=start_date,
                    end_date=end_date,
                    fields=None,
                    fetch=lambda code=code: self._fetch_one(
                        code, start_date, end_date, interval
                    ),
                )
                if df is not None and not df.empty:
                    # Aggregate after cache retrieval so older cached hourly
                    # bars also honor 4H requests. Match yfinance's binning.
                    if str(interval).strip().upper() == "4H":
                        attrs = dict(df.attrs)
                        df = df.resample("4h").agg(
                            {
                                "open": "first",
                                "high": "max",
                                "low": "min",
                                "close": "last",
                                "volume": "sum",
                            }
                        )
                        df = df.dropna(subset=["open", "high", "low", "close"])
                        df.index.name = "trade_date"
                        df.attrs = attrs
                    if not df.empty:
                        result[code] = df
            except Exception as exc:
                self.fetch_errors[code] = acquisition_error_kind(exc)
                logger.warning("yahoo failed for %s: %s", code, exc)
        return result

    def _fetch_one(
        self, code: str, start_date: str, end_date: str, interval: str
    ) -> Optional[pd.DataFrame]:
        """Fetch and normalize one symbol's chart, or ``None`` when unusable.

        Args:
            code: A single project symbol.
            start_date: Inclusive start date (``YYYY-MM-DD``).
            end_date: Inclusive end date (``YYYY-MM-DD``).
            interval: Backtest interval string.

        Returns:
            The OHLCV DataFrame for *code*, ``None`` if it is unsupported or
            Yahoo returns no usable bars.
        """
        if not is_nse_or_bse(code):
            return None

        # period2 is exclusive on Yahoo; extend one day past end_date so the
        # final inclusive bar is fetched, then clip precisely in _rows_to_frame.
        # Intraday windows are exchange-local days, which can start or end
        # up to a day either side of the UTC day; fetch that margin too.
        margin = 86400 if is_intraday_interval(interval) else 0
        period1 = _epoch_seconds(start_date) - margin
        period2 = _epoch_seconds(end_date) + 86400 + margin

        rows, currency = yahoo_client.get_chart(
            code,
            interval=_to_yahoo_interval(interval),
            period1=period1,
            period2=period2,
        )
        frame = _rows_to_frame(rows, start_date, end_date, interval)
        frame = normalize_declared_quote_currency(frame, code, currency)
        return frame if not frame.empty else None
