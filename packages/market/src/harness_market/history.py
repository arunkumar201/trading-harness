"""Daily history from the store, shaped like ``harness.market.MarketDataProvider``.

This is how stored prices reach the API, the backtests and paper trading. Raw prices stay raw on
disk; splits, bonuses and dividends are applied when reading, and only those whose ex-date is on
or before the newest day asked for, so a past view never knows about a later action.
"""

from __future__ import annotations

import difflib
import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime

import pandas as pd
from harness.market import (
    FIELDS,
    Bar,
    DataMeta,
    Instrument,
    Panel,
    ShareAction,
    UnknownSymbol,
    splits_and_bonuses,
)
from harness.quality import check_bars
from harness.tools import ToolError
from oq_data.corporate_actions import adjust_prices, empty_actions

from harness_market.ids import InstrumentId
from harness_market.providers.base import HistorySource
from harness_market.session import IST, MarketCalendar
from harness_market.store import BarStore
from harness_market.types import TimeBar


@dataclass(frozen=True)
class _Cached:
    by_symbol: dict[str, pd.DataFrame]
    newest: date | None
    sources: list[str]


def backfill(
    source: HistorySource,
    store: BarStore,
    instruments: Sequence[InstrumentId],
    start: date,
    end: date,
    *,
    calendar: MarketCalendar | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(IST),
) -> int:
    """Copy daily bars from a source into the store. Safe to repeat.

    Rows of a real source for a holiday, a weekend or a day still trading are left out.
    """
    if (source.synthetic, source.adjusted) != (store.synthetic, store.adjusted):
        raise ValueError("The source and the store disagree on sample/real or raw/adjusted.")
    bars = source.daily(instruments, start, end)
    # Exchange files name their own day, so their rows are not second-guessed.
    if not source.synthetic and not getattr(source, "dated_rows", False):
        calendar, now = calendar or MarketCalendar(), clock()
        bars = [b for b in bars if calendar.finished(b.start.astimezone(IST).date(), now)]
    if store.adjusted:
        _refuse_half_restated(store, bars, start, end)
    return store.write(bars)


def _refuse_half_restated(store: BarStore, bars: list[TimeBar], start: date, end: date) -> None:
    """An adjusted source rewrites its past after a split or dividend. Replacing only some days
    would leave two price bases side by side, which looks like a crash that never happened."""
    stored: dict[InstrumentId, dict[date, TimeBar]] = {}
    for old in store.read("1d", [b.instrument for b in bars]):
        stored.setdefault(old.instrument, {})[old.start.astimezone(IST).date()] = old
    fetched: dict[InstrumentId, dict[date, TimeBar]] = {}
    for bar in bars:
        fetched.setdefault(bar.instrument, {})[bar.start.astimezone(IST).date()] = bar
    for instrument, new in fetched.items():
        have = stored.get(instrument)
        if not have:
            continue
        first, last = min(have), max(have)
        if start <= first and end >= last:
            continue  # the whole stored range is replaced
        if new.keys() - have.keys() and not new.keys() & have.keys():
            raise ValueError(f"{instrument}: the new days must overlap some stored days.")
        # Adding days outside it is only safe if a shared day shows the same price basis.
        for edge, outside in ((last, max(new) > last), (first, min(new) < first)):
            if outside and edge not in new:
                raise ValueError(
                    f"{instrument}: the new days must overlap the stored {edge}, to show "
                    "that the source has not restated its past prices."
                )
        for day, bar in new.items():
            previous = have.get(day)
            if previous and abs(bar.close - previous.close) * 1000 > previous.close:
                raise ValueError(
                    f"The source has restated past prices of {instrument}. "
                    f"Backfill it from {first} to {last} or wider in one go."
                )


class StoredHistory:
    """One exchange's daily bars as wide or per-stock frames, keyed by bare symbol.

    ``actions`` must use this exchange's own symbols.
    """

    name = "market_store"

    def __init__(
        self,
        store: BarStore,
        *,
        actions: pd.DataFrame | None = None,
        instruments: dict[str, Instrument] | None = None,
        exchange: str = "NSE",
        calendar: MarketCalendar | None = None,
        version: str | None = None,
    ) -> None:
        """``version`` reads one stored dataset version for ever, so a result can be repeated."""
        self._version = version
        self.synthetic = store.synthetic
        self._store = store
        self._actions = empty_actions() if actions is None else actions.copy()
        self._details = instruments or {}
        self._exchange = exchange
        self._calendar = calendar or MarketCalendar()
        self._cache: tuple[object, _Cached] | None = None

    def adjustment_version(self) -> str:
        rows = self._actions.sort_values(list(self._actions.columns)).to_csv(index=False)
        return hashlib.sha256(rows.encode()).hexdigest()[:16]

    def instruments(self) -> list[Instrument]:
        return [
            self._details.get(s)
            or Instrument(symbol=s, name="", sector="", exchange=self._exchange)
            for s in self._load().by_symbol
        ]

    def every_symbol(self) -> list[str]:
        """Also the stocks that no longer trade, which a fair test of the past must hold."""
        return list(self._load().by_symbol)

    def last_session(self) -> date:
        newest = self._load().newest
        if newest is None:
            raise ToolError("No daily prices are stored yet. Run a backfill first.")
        return newest

    def meta(self) -> DataMeta:
        cached = self._load()
        issues = []
        if self._store.adjusted:
            adjusted = True
            issues.append(
                "The source adjusted these prices when they were fetched, so a view of a past "
                "day includes later splits and dividends."
            )
        else:
            adjusted = bool(set(self._actions["symbol"]) & set(cached.by_symbol))
            if self._actions.empty:
                issues.append("No corporate actions are loaded, so splits show as jumps.")
            elif not adjusted:
                issues.append("No loaded corporate action matches these stocks.")
        if self.synthetic:
            issues.append("These are sample prices.")
        return DataMeta(
            source=f"Stored daily bars ({', '.join(cached.sources) or 'none'})",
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

    def raw_closes(
        self, symbols: list[str], start: date | None = None, end: date | None = None
    ) -> pd.DataFrame:
        """Closes as stored. A source that adjusts its own prices has already restated them."""
        wanted = list(dict.fromkeys(s.strip().upper() for s in symbols))
        frame = self._stored(wanted, end)
        if start:
            frame = frame[frame["date"] >= pd.Timestamp(start)]
        return frame.pivot(index="date", columns="symbol", values="close").reindex(columns=wanted)

    def share_actions(self, symbols: list[str], start: date, end: date) -> list[ShareAction]:
        mine = self._actions[self._actions["symbol"].isin(symbols)]
        found = [a for a in splits_and_bonuses(mine) if start <= a.ex_date <= end]
        return sorted(found, key=lambda a: a.ex_date)

    def _load(self) -> _Cached:
        # Paper trading asks for the newest session on every order, so read only after a change.
        stamp = self._version or self._store.stamp("1d")
        if self._cache is None or self._cache[0] != stamp:
            frame = self._store.daily_frame(version=stamp or None)
            frame = frame[frame["exchange"] == self._exchange]
            frame = frame.sort_values(["symbol", "date"]).reset_index(drop=True)
            columns = frame[["date", "symbol", *FIELDS]]
            by_symbol = {
                str(symbol): columns.iloc[rows[0] : rows[-1] + 1]
                for symbol, rows in frame.groupby("symbol").indices.items()
            }
            newest = None if frame.empty else frame["date"].max().date()
            cached = _Cached(by_symbol, newest, sorted(frame["source"].unique()))
            self._cache = (stamp, cached)
        return self._cache[1]

    def _stored(self, symbols: list[str], end: date | None) -> pd.DataFrame:
        by_symbol = self._load().by_symbol
        unknown = sorted(set(symbols) - set(by_symbol))
        if unknown:
            near = difflib.get_close_matches(unknown[0], list(by_symbol), n=3)
            hint = f" Did you mean {', '.join(near)}?" if near else ""
            raise UnknownSymbol(f"There are no prices for {', '.join(unknown)}.{hint}")
        frame = pd.concat([by_symbol[s] for s in symbols])
        if end:
            frame = frame[frame["date"] <= pd.Timestamp(end)]
        return frame.reset_index(drop=True)

    def _frame(self, symbols: list[str], end: date | None) -> pd.DataFrame:
        """The stored rows with the actions known by then applied."""
        frame = self._stored(symbols, end)
        if self._store.adjusted or self._actions.empty or frame.empty:
            return frame
        known = self._actions[pd.to_datetime(self._actions["ex_date"]) <= frame["date"].max()]
        adjusted: pd.DataFrame = adjust_prices(frame, known)
        return adjusted
