"""Daily history from the store, shaped like ``harness.market.MarketDataProvider``.

This is how stored prices reach the API, the backtests and paper trading. Raw prices stay raw on
disk; splits, bonuses and dividends are applied when reading, and only those whose ex-date is on
or before the newest day asked for, so a past view never knows about a later action.
"""

from __future__ import annotations

import difflib
import hashlib
from collections.abc import Sequence
from datetime import date

import pandas as pd
from harness.market import FIELDS, Bar, DataMeta, Instrument, Panel, UnknownSymbol
from harness.quality import check_bars
from harness.tools import ToolError
from oq_data.corporate_actions import adjust_prices, empty_actions

from harness_market.ids import InstrumentId
from harness_market.providers.base import HistorySource
from harness_market.session import IST, MarketCalendar
from harness_market.store import BarStore
from harness_market.types import TimeBar


def backfill(
    source: HistorySource,
    store: BarStore,
    instruments: Sequence[InstrumentId],
    start: date,
    end: date,
) -> int:
    """Copy daily bars from a source into the store. Safe to repeat."""
    if (source.synthetic, source.adjusted) != (store.synthetic, store.adjusted):
        raise ValueError("The source and the store disagree on sample/real or raw/adjusted.")
    return store.write(source.daily(instruments, start, end))


class StoredHistory:
    """One exchange's daily bars as wide or per-stock frames, keyed by bare symbol."""

    name = "market_store"

    def __init__(
        self,
        store: BarStore,
        *,
        actions: pd.DataFrame | None = None,
        instruments: dict[str, Instrument] | None = None,
        exchange: str = "NSE",
        calendar: MarketCalendar | None = None,
    ) -> None:
        self.synthetic = store.synthetic
        self._store = store
        self._actions = empty_actions() if actions is None else actions.copy()
        self._details = instruments or {}
        self._exchange = exchange
        self._calendar = calendar or MarketCalendar()
        self._cache: tuple[object, list[TimeBar]] | None = None

    def adjustment_version(self) -> str:
        rows = self._actions.sort_values(list(self._actions.columns)).to_csv(index=False)
        return hashlib.sha256(rows.encode()).hexdigest()[:16]

    def instruments(self) -> list[Instrument]:
        symbols = sorted({b.instrument.symbol for b in self._bars()})
        return [
            self._details.get(s)
            or Instrument(symbol=s, name="", sector="", exchange=self._exchange)
            for s in symbols
        ]

    def last_session(self) -> date:
        bars = self._bars()
        if not bars:
            raise ToolError("No daily prices are stored yet. Run a backfill first.")
        return max(b.start.astimezone(IST).date() for b in bars)

    def meta(self) -> DataMeta:
        adjusted = self._store.adjusted or not self._actions.empty
        issues = [] if adjusted else ["No corporate actions are loaded, so splits show as jumps."]
        if self.synthetic:
            issues.append("These are sample prices.")
        sources = sorted({b.source for b in self._bars()})
        return DataMeta(
            source=f"Stored daily bars ({', '.join(sources) or 'none'})",
            as_of=self.last_session(),
            adjusted=adjusted,
            synthetic=self.synthetic,
            issues=issues,
        )

    def bars(
        self, symbol: str, start: date | None = None, end: date | None = None
    ) -> tuple[list[Bar], DataMeta]:
        wanted = symbol.strip().upper()
        frame = self._frame([wanted], end)
        if start:
            frame = frame[frame["date"] >= pd.Timestamp(start)]
        columns = [frame[f].tolist() for f in FIELDS]
        bars = [
            Bar(date=d, open=o, high=h, low=lo, close=c, volume=int(v))
            for d, o, h, lo, c, v in zip(frame["date"].dt.date, *columns, strict=True)
        ]
        if not bars:
            raise ToolError(f"There are no prices for {wanted} in that date range.")
        meta = self.meta()
        meta.issues += [f"{i.date}: {i.detail}" for i in check_bars(bars, self._calendar.base)[:20]]
        return bars, meta

    def panel(
        self, symbols: list[str], start: date | None = None, end: date | None = None
    ) -> Panel:
        wanted = list(dict.fromkeys(s.strip().upper() for s in symbols))
        frame = self._frame(wanted, end)
        if start:
            frame = frame[frame["date"] >= pd.Timestamp(start)]
        return {
            f: frame.pivot(index="date", columns="symbol", values=f).reindex(columns=wanted)
            for f in FIELDS
        }

    def _bars(self, instruments: list[InstrumentId] | None = None) -> list[TimeBar]:
        # Paper trading asks for the newest session on every order, so read only after a change.
        stamp = self._store.stamp("1d")
        if self._cache is None or self._cache[0] != stamp:
            bars = self._store.read("1d")
            self._cache = (stamp, [b for b in bars if b.instrument.exchange == self._exchange])
        if instruments is None:
            return self._cache[1]
        wanted = set(instruments)
        return [b for b in self._cache[1] if b.instrument in wanted]

    def _frame(self, symbols: list[str], end: date | None) -> pd.DataFrame:
        try:
            ids = [InstrumentId.of(s, self._exchange) for s in symbols]
        except ValueError as error:
            raise UnknownSymbol(str(error)) from None
        bars = self._bars(ids)
        unknown = sorted(set(symbols) - {b.instrument.symbol for b in bars})
        if unknown:
            known = [i.symbol for i in self.instruments()]
            near = difflib.get_close_matches(unknown[0], known, n=3)
            hint = f" Did you mean {', '.join(near)}?" if near else ""
            raise UnknownSymbol(f"There are no prices for {', '.join(unknown)}.{hint}")
        frame = pd.DataFrame(
            {
                "date": pd.to_datetime([b.start.astimezone(IST).date() for b in bars]),
                "symbol": [b.instrument.symbol for b in bars],
                **{f: [float(getattr(b, f)) for b in bars] for f in FIELDS},
            }
        )
        if end:
            frame = frame[frame["date"] <= pd.Timestamp(end)]
        frame = frame.reset_index(drop=True)
        if self._store.adjusted or self._actions.empty or frame.empty:
            return frame
        known = self._actions[pd.to_datetime(self._actions["ex_date"]) <= frame["date"].max()]
        adjusted: pd.DataFrame = adjust_prices(frame, known)
        return adjusted
