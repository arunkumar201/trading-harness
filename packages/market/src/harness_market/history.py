"""Daily history from the store, shaped like ``harness.market.MarketDataProvider``.

This is how stored prices reach the API, the backtests and paper trading. Raw prices stay raw on
disk; splits, bonuses and dividends are applied when reading, and only those whose ex-date is on
or before the newest day asked for, so a past view never knows about a later action.
"""

from __future__ import annotations

import difflib
import hashlib
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from functools import cached_property
from typing import cast

import numpy as np
import pandas as pd
from harness.market import (
    FIELDS,
    Bar,
    DataMeta,
    Instrument,
    NoPrices,
    Panel,
    ShareAction,
    UnknownSymbol,
    splits_and_bonuses,
)
from harness.quality import check_bars
from harness.tools import ToolError
from oq_data.corporate_actions import adjust_prices, empty_actions

from harness_market.ids import InstrumentId
from harness_market.listings import ListNames
from harness_market.providers.base import HistorySource
from harness_market.reference import NamesFile
from harness_market.session import IST, MarketCalendar
from harness_market.share_actions import ShareActionFile
from harness_market.store import BarStore
from harness_market.types import TimeBar


@dataclass(frozen=True)
class _Cached:
    by_symbol: dict[str, pd.DataFrame]
    newest: date | None
    sources: list[str]
    actions: pd.DataFrame
    wide: Panel
    """Every stock, with the actions up to ``newest`` applied."""
    trading: list[str]
    """The stocks with a price on ``newest``."""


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

    ``actions`` must use this exchange's own symbols. A file of them is read again when it changes.
    """

    name = "market_store"

    def __init__(
        self,
        store: BarStore,
        *,
        actions: pd.DataFrame | ShareActionFile | None = None,
        instruments: dict[str, Instrument] | NamesFile | None = None,
        names: ListNames | None = None,
        exchange: str = "NSE",
        calendar: MarketCalendar | None = None,
        version: str | None = None,
    ) -> None:
        """``version`` reads one stored dataset version for ever, so a result can be repeated.

        ``names`` only fills a blank name or ISIN of a stock that has prices."""
        self._version = version
        self.synthetic = store.synthetic
        self._store = store
        self._file = actions if isinstance(actions, ShareActionFile) else None
        self._given = actions.copy() if isinstance(actions, pd.DataFrame) else empty_actions()
        self._details = instruments or {}
        self._names = names
        self._exchange = exchange
        self._calendar = calendar or MarketCalendar()
        self._cache: tuple[object, _Cached] | None = None
        self._lock = threading.Lock()

    @cached_property
    def bse(self) -> StoredHistory:
        """BSE's bars in the same store, by scrip code. No NSE action or name applies to them."""
        return StoredHistory(
            self._store, exchange="BSE", calendar=self._calendar, version=self._version
        )

    @property
    def _actions(self) -> pd.DataFrame:
        return self._load().actions

    def adjustment_version(self) -> str:
        actions = self._actions
        rows = actions.sort_values(list(actions.columns)).to_csv(index=False)
        return hashlib.sha256(rows.encode()).hexdigest()[:16]

    def instruments(self) -> list[Instrument]:
        """Stocks that traded in the newest session. Older bars of others can still be read."""
        cached = self._load()
        details = self._details
        if isinstance(details, NamesFile):
            details = details.details()
        listed = self._names.details() if self._names else {}
        out = []
        for s in cached.trading:
            found = details.get(s)
            found = found or Instrument(symbol=s, name="", sector="", exchange=self._exchange)
            if s in listed and not (found.name and found.isin):
                name, isin = listed[s]
                blanks = {"name": found.name or name, "isin": found.isin or isin or None}
                found = found.model_copy(update=blanks)
            out.append(found)
        return out

    def every_symbol(self) -> list[str]:
        """Also the stocks that no longer trade, which a fair test of the past must hold."""
        return list(self._load().by_symbol)

    def last_dates(self) -> dict[str, date]:
        """The day of every symbol's newest bar, also of one that no longer trades."""
        return {s: rows["date"].iloc[-1].date() for s, rows in self._load().by_symbol.items()}

    def last_session(self) -> date:
        newest = self._load().newest
        if newest is None:
            raise NoPrices("No daily prices loaded yet. Load past days in the Data panel.")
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
        self._refuse_unknown(wanted)
        cached = self._load()
        if self._later_action(cached, wanted, end):
            frame = self._frame(wanted, end)
            if start:
                frame = frame[frame["date"] >= pd.Timestamp(start)]
            return {
                f: frame.pivot(index="date", columns="symbol", values=f).reindex(columns=wanted)
                for f in FIELDS
            }
        index = cached.wide["close"].index
        first = 0 if start is None else index.searchsorted(pd.Timestamp(start), side="left")
        last = len(index) if end is None else index.searchsorted(pd.Timestamp(end), side="right")
        places = cached.wide["close"].columns.get_indexer(pd.Index(wanted))
        close = cached.wide["close"].to_numpy()[first:last][:, places]
        traded = np.isfinite(close).any(axis=1)
        columns = pd.Index(wanted, name="symbol")
        return {
            f: pd.DataFrame(
                cached.wide[f].to_numpy()[first:last][:, places][traded],
                index=index[first:last][traded],
                columns=columns,
            )
            for f in FIELDS
        }

    @staticmethod
    def _later_action(cached: _Cached, symbols: list[str], end: date | None) -> bool:
        """Whether a view up to ``end`` must not know of a split that ``cached.wide`` has."""
        if end is None or cached.actions.empty or cached.newest is None or end >= cached.newest:
            return False
        ex_dates = pd.to_datetime(cached.actions["ex_date"])
        later = (ex_dates > pd.Timestamp(end)) & (ex_dates <= pd.Timestamp(cached.newest))
        return bool(cached.actions["symbol"][later].isin(symbols).any())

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
        stamp = (
            self._version or self._store.stamp("1d"),
            self._file.stamp() if self._file else None,
        )
        cache = self._cache
        if cache is None or cache[0] != stamp:
            with self._lock:  # a read takes seconds, so callers wait for one and share it
                cache = self._cache
                if cache is None or cache[0] != stamp:
                    cache = self._cache = (stamp, self._read(stamp[0]))
        return cache[1]

    def _read(self, version: str) -> _Cached:
        actions = self._file.frame() if self._file else self._given
        frame = self._store.daily_frame(version=version or None)
        frame = frame[frame["exchange"] == self._exchange]
        frame = frame.sort_values(["symbol", "date"]).reset_index(drop=True)
        columns = frame[["date", "symbol", *FIELDS]]
        by_symbol = {
            str(symbol): columns.iloc[rows[0] : rows[-1] + 1]
            for symbol, rows in frame.groupby("symbol").indices.items()
        }
        last = frame["date"].max()
        newest = None if frame.empty else last.date()
        trading = frame["symbol"][frame["date"] == last].unique().tolist()
        adjusted = self._adjusted(columns, actions)
        # All five at once is over three times as fast. An empty store has no columns to split.
        table = adjusted.pivot(index="date", columns="symbol", values=list(FIELDS)).astype(float)
        if frame.empty:
            wide = dict.fromkeys(FIELDS, table.droplevel(0, axis=1))
        else:
            wide = {f: cast("pd.DataFrame", table[f]) for f in FIELDS}
        sources = sorted(frame["source"].unique())
        return _Cached(by_symbol, newest, sources, actions, wide, trading)

    def _refuse_unknown(self, symbols: list[str]) -> None:
        by_symbol = self._load().by_symbol
        unknown = sorted(set(symbols) - set(by_symbol))
        if unknown:
            near = difflib.get_close_matches(unknown[0], list(by_symbol), n=3)
            hint = f" Did you mean {', '.join(near)}?" if near else ""
            raise UnknownSymbol(f"There are no prices for {', '.join(unknown)}.{hint}")

    def _stored(self, symbols: list[str], end: date | None) -> pd.DataFrame:
        self._refuse_unknown(symbols)
        by_symbol = self._load().by_symbol
        frame = pd.concat([by_symbol[s] for s in symbols])
        if end:
            frame = frame[frame["date"] <= pd.Timestamp(end)]
        return frame.reset_index(drop=True)

    def _frame(self, symbols: list[str], end: date | None) -> pd.DataFrame:
        """The stored rows with the actions known by then applied."""
        return self._adjusted(self._stored(symbols, end), self._actions)

    def _adjusted(self, frame: pd.DataFrame, actions: pd.DataFrame) -> pd.DataFrame:
        """``frame`` with the actions up to its newest day applied."""
        if self._store.adjusted or actions.empty or frame.empty:
            return frame
        known = actions[pd.to_datetime(actions["ex_date"]) <= frame["date"].max()]
        moved = frame["symbol"].isin(set(known["symbol"]))
        if not moved.any():
            return frame
        # One stock at a time: adjust_prices looks through its whole frame for each of them.
        parts = [
            adjust_prices(rows, known[known["symbol"] == symbol])
            for symbol, rows in frame[moved].groupby("symbol", sort=False)
        ]
        return pd.concat([frame[~moved], *parts]).sort_values(["symbol", "date"], kind="stable")
