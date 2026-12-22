"""What really happened after each forecast.

Entry is the open of the next market session and exit is the close of session ``t+horizon``.
Stocks that are suspended, locked at a circuit limit or delisted are kept, because dropping them
would make the past look better than it was.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .data import MarketData
from .types import ForecastSpec

# Loss assumed when a stock is delisted and nobody recorded what holders received.
UNKNOWN_DELISTING_LOSS = 0.5
# A one-price bar that moved at least this much is treated as locked at a circuit limit.
_LOCK_MOVE = 0.019

LABEL_COLUMNS = ("entry_filled", "ret", "positive", "target_hit", "loss_hit", "label_end")


def _forward_extreme(values: np.ndarray, horizon: int, largest: bool) -> np.ndarray:
    """Extreme of rows t+1..t+horizon, ignoring missing sessions."""
    ahead = pd.DataFrame(values[::-1]).rolling(horizon, min_periods=1)
    rolled = (ahead.max() if largest else ahead.min()).to_numpy()[::-1]
    out = np.full_like(values, np.nan)
    out[:-1] = rolled[1:]
    return out


def build_labels(data: MarketData, keys: pd.DataFrame, spec: ForecastSpec) -> pd.DataFrame:
    """Labels aligned row by row with ``keys`` (instrument_id, session).

    ``ret`` is NaN when the outcome is not known yet, or when the order could not be filled at
    the next open. ``entry_filled`` tells these apart: False means no purchase happened, so
    the money stayed in cash. It is also False on the newest session, which has no next open yet.
    ``label_end`` is the last session the label looked at; purging uses it.
    """
    sessions = data.sessions
    count, horizon = len(sessions), spec.horizon
    wide = {
        name: data.bars.pivot(index="session", columns="instrument_id", values=name)
        for name in ("open", "high", "low", "close", "volume")
    }
    names = wide["close"].columns
    # A bar without volume is a placeholder: nobody could buy or sell at its prices.
    traded = wide["volume"].to_numpy(dtype="float64") > 0
    o, h, low, c = (
        np.where(traded, wide[x].to_numpy(dtype="float64"), np.nan)
        for x in ("open", "high", "low", "close")
    )
    previous = pd.DataFrame(c).ffill().shift(1).to_numpy()
    with np.errstate(invalid="ignore"):
        locked = traded & (h == low) & (np.abs(c / previous - 1) >= _LOCK_MOVE)
        can_buy = traded & ~(locked & (c > previous))
        can_sell = traded & ~(locked & (c < previous))

    # next_exit[i, j]: first session at or after i on which stock j can really be sold.
    marks = np.where(can_sell, np.arange(count)[:, None], count)
    next_exit = np.minimum.accumulate(marks[::-1], axis=0)[::-1]
    last_close = pd.DataFrame(c).ffill().to_numpy()[-1]

    column = names.get_indexer(pd.Index(keys["instrument_id"]))
    row = sessions.get_indexer(pd.DatetimeIndex(keys["session"]))
    if (column < 0).any() or (row < 0).any():
        raise ValueError("keys has a stock or session that is not in the bars")
    n = len(keys)
    entry_row = row + 1
    planned = row + horizon
    has_entry_session = entry_row < count
    filled = np.zeros(n, dtype=bool)
    filled[has_entry_session] = can_buy[entry_row[has_entry_session], column[has_entry_session]]
    entry = np.full(n, np.nan)
    entry[filled] = o[entry_row[filled], column[filled]]

    exit_row = np.full(n, count)
    due = planned < count
    exit_row[due] = next_exit[planned[due], column[due]]
    sold = filled & (exit_row < count)
    exit_price = np.full(n, np.nan)
    exit_price[sold] = c[exit_row[sold], column[sold]]

    # Delisted before it could be sold: settle at the recorded price, or assume a heavy loss.
    gone = data.delistings.set_index("instrument_id")["terminal_price"]
    terminal = gone.reindex(names).to_numpy(dtype="float64")
    terminal = np.where(np.isnan(terminal), last_close * (1 - UNKNOWN_DELISTING_LOSS), terminal)
    is_gone = np.isin(names.to_numpy(), gone.index.to_numpy())
    # What holders got is known one session after the later of the last trade and the delisting.
    last_row = np.where(traded.any(axis=0), count - 1 - traded[::-1].argmax(axis=0), count - 1)
    off = data.delistings.set_index("instrument_id")["last_session"].reindex(names)
    off_row = sessions.searchsorted(off.fillna(sessions[0]), side="right") - 1
    past_end = (off > sessions[-1]).to_numpy()
    known_row = np.where(past_end, count, np.maximum(last_row, off_row) + 1)
    settled_row = np.maximum(planned, known_row[column])
    settled = filled & due & ~sold & is_gone[column] & (settled_row < count)
    exit_price[settled] = terminal[column[settled]]

    known = sold | settled
    ret = np.where(known, exit_price / entry - 1, np.nan)
    highest = _forward_extreme(h, horizon, largest=True)[row, column]
    lowest = _forward_extreme(low, horizon, largest=False)[row, column]
    target_hit = highest >= entry * (1 + spec.target)
    loss_hit = (lowest <= entry * (1 - spec.loss)) | (settled & (ret <= -spec.loss))
    waiting = filled & due & ~sold & is_gone[column] & ~settled
    end_row = np.where(sold, exit_row, np.where(settled, settled_row, planned))
    end_row = np.where(waiting, count, end_row)
    end = np.full(n, np.datetime64("NaT", "ns"), dtype="datetime64[ns]")
    inside = end_row < count
    end[inside] = sessions.to_numpy()[end_row[inside]]
    return pd.DataFrame(
        {
            "entry_filled": filled,
            "ret": ret,
            "positive": np.where(known, ret > 0, np.nan).astype("float64"),
            "target_hit": np.where(known, target_hit, np.nan).astype("float64"),
            "loss_hit": np.where(known, loss_hit, np.nan).astype("float64"),
            "label_end": end,
        },
        index=keys.index,
    )
