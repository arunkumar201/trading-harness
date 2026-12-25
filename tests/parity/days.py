"""The days that the backtest and paper trading both play. ``parity_core.py`` reads them too."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time

import pandas as pd
from harness.calendar import IST
from harness.construction import Sizing, equal_weight
from harness.market import MarketDataProvider, ShareAction, SyntheticProvider
from harness.research import BacktestSpec
from harness.sample import DAY, SEED, read_trades
from harness.strategy import BarView, PortfolioView, Signal, Strategy
from harness.testing import FrameProvider
from harness_backtest import RankedStrategy
from harness_backtest.replay import sessions


@dataclass(frozen=True)
class Play:
    """One strategy on some sessions. ``instruments`` is the text of an instrument file."""

    source: Callable[[], MarketDataProvider]
    strategy: Callable[[], Strategy]
    start: date
    sizing: Sizing = equal_weight
    instruments: str | None = None

    def days(self) -> list[date]:
        return sessions(self.source(), self.start, None)


# --- the recorded day ----------------------------------------------------------------------------

RECORDED = sorted({t.quote.instrument_id.symbol for t in read_trades()})


def _momentum() -> Strategy:
    spec = BacktestSpec(symbols=RECORDED, lookback=5, top_n=4, rebalance_days=1)
    return RankedStrategy(spec)


# --- a hard day, and what comes before and after it -----------------------------------------------

D = [date(2026, 12, day) for day in (14, 15, 16, 17, 18, 21, 22, 23)]
HARD_DAY = D[5]
CLOSES = {
    "BONUS": [800, 800, 804, 402, 404, 404, 404, 404],
    # Its band is 5%, so it closes locked at the top twice: on the 15th and on the hard day.
    "LOCKED": [100, 105, 106, 106, 106, 111.3, 111, 111],
    # 40 paise short of the daily loss limit on the hard day, until that day's orders cost more.
    "FALLS": [500, 500, 505, 505, 505, 410.4, 410, 410],
    "LOTS": [100, 100, 100, 100, 100, 100, 100, 100],
    "CALM": [200, 200, 200, 200, 200, 200, 200, 200],
}
WANTED: list[Mapping[str, float] | None] = [
    {"BONUS": 0.1, "FALLS": 0.19, "LOCKED": 0.1, "LOTS": 0.0501},  # LOTS: not a whole lot
    None,
    {"BONUS": 0.05, "FALLS": 0.19, "LOCKED": 0.1},
    None,  # the bonus
    {"FALLS": 0.19, "LOCKED": 0.15, "CALM": 0.05},  # sells BONUS, and LOCKED can't be bought
    {"CALM": 0.1},  # refused: the loss limit has just stopped trading
]
MASTER = "\n".join(
    [
        "instrument_uid,exchange,symbol,isin,name,series,sector,tick_size,lot_size,"
        "circuit_band_pct,valid_from,valid_to,source,closing_auction",
        *(
            f"{n},NSE,{symbol},INE00000000{n},{symbol},EQ,,0.05,{lot},{band},2020-01-01,,test,false"
            for n, (symbol, lot, band) in enumerate(
                [
                    ("BONUS", 1, 20),
                    ("LOCKED", 1, 5),
                    ("FALLS", 1, 20),
                    ("LOTS", 100, 20),
                    ("CALM", 1, 20),
                ]
            )
        ),
        "",
    ]
)


class Scripted:
    """Wants what is written in ``WANTED``, one row for each session."""

    id = "scripted"

    def __init__(self) -> None:
        self._rows = list(WANTED)

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal] | None:
        row = self._rows.pop(0) if self._rows else None
        return None if row is None else [Signal(s, w) for s, w in row.items()]


def _as_written(signals: Sequence[Signal], bars: BarView) -> dict[str, float]:
    return {s.symbol: s.strength for s in signals}


def _hard_prices() -> MarketDataProvider:
    frame = pd.DataFrame(CLOSES, index=pd.DatetimeIndex(D))
    return FrameProvider(frame, actions=[ShareAction(symbol="BONUS", ex_date=D[3], ratio=2)])


def close_of(day: date) -> datetime:
    """When the strategy decides, after the close."""
    return datetime.combine(day, time(16, 30), IST)


PLAYS = {
    # Ends with the recorded day, whose last trades are that day's closes.
    "recorded": Play(lambda: SyntheticProvider(seed=SEED, end=DAY), _momentum, date(2026, 12, 14)),
    "hard": Play(_hard_prices, Scripted, D[0], _as_written, MASTER),
}
