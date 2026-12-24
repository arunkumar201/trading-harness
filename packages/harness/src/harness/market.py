"""Daily prices for Indian equities, behind one small interface."""

from __future__ import annotations

import difflib
import threading
from collections import Counter
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Protocol, cast, runtime_checkable

import numpy as np
import pandas as pd
from oq_data import corporate_actions, storage
from oq_data.config import DataPaths, get_paths
from pydantic import BaseModel, Field

from harness.calendar import SessionCalendar
from harness.domain import DataMeta, Instrument
from harness.quality import check_bars
from harness.tools import ToolError

FIELDS = ("open", "high", "low", "close", "volume")
Panel = dict[str, pd.DataFrame]


class Bar(BaseModel):
    """One session's prices in INR and the shares traded."""

    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int


class ShareAction(BaseModel):
    """A split or bonus: from ``ex_date``, one share held before is ``ratio`` shares."""

    symbol: str
    ex_date: date
    ratio: float = Field(gt=0)


class UnknownSymbol(ToolError):
    """The provider has no such symbol."""


@runtime_checkable
class MarketDataProvider(Protocol):
    name: str
    synthetic: bool

    def instruments(self) -> list[Instrument]: ...

    def last_session(self) -> date:
        """The newest session with data. Must be cheap: paper trading calls it on every order."""
        ...

    def meta(self) -> DataMeta: ...

    def bars(
        self, symbol: str, start: date | None = None, end: date | None = None
    ) -> tuple[list[Bar], DataMeta]: ...

    def panel(
        self, symbols: list[str], start: date | None = None, end: date | None = None
    ) -> Panel:
        """Wide frames keyed open/high/low/close/volume: sessions down, symbols across."""
        ...

    def raw_closes(
        self, symbols: list[str], start: date | None = None, end: date | None = None
    ) -> pd.DataFrame:
        """Closes as traded, not adjusted for later splits or dividends."""
        ...

    def share_actions(self, symbols: list[str], start: date, end: date) -> list[ShareAction]:
        """Splits and bonuses with an ``ex_date`` from ``start`` to ``end``, oldest first."""
        ...


def listings(provider: MarketDataProvider) -> list[Instrument]:
    """Everything that can be looked up, watched and traded.

    ``instruments`` has each company once and is what rankings, backtests and forecasts read. A
    provider that also has BSE prices adds those listings here, as ``BSE:RELIANCE``.
    """
    also: Callable[[], list[Instrument]] | None = getattr(provider, "bse_listings", None)
    return [*provider.instruments(), *(also() if also is not None else [])]


class _FrameProvider:
    """Shared reads over cached wide frames. Subclasses supply ``_panel``."""

    name: str
    synthetic: bool

    def _panel(self) -> Panel:
        raise NotImplementedError

    def meta(self) -> DataMeta:
        raise NotImplementedError

    def last_session(self) -> date:
        return cast("pd.Timestamp", self._panel()["close"].index[-1]).date()

    def every_symbol(self) -> list[str]:
        """Also the stocks that no longer trade, which a fair test of the past must hold."""
        return [str(symbol) for symbol in self._panel()["close"].columns]

    def _known(self, symbols: list[str], close: pd.DataFrame) -> list[str]:
        wanted = list(dict.fromkeys(s.strip().upper() for s in symbols))
        unknown = [s for s in wanted if s not in close.columns]
        if unknown:
            prefix = BSE if unknown[0].startswith(BSE) else ""
            known = [str(c) for c in close.columns if str(c).startswith(BSE) == bool(prefix)]
            near = difflib.get_close_matches(unknown[0], known, n=3)
            hint = f" Did you mean {', '.join(near)}?" if near else ""
            demo = " This is demo data with made-up companies." if self.synthetic else ""
            raise UnknownSymbol(f"There are no prices for {', '.join(unknown)}.{hint}{demo}")
        return wanted

    def bars(
        self, symbol: str, start: date | None = None, end: date | None = None
    ) -> tuple[list[Bar], DataMeta]:
        panel = self._panel()
        (known,) = self._known([symbol], panel["close"])
        rows = _between(panel["close"].index, start, end)
        columns = [panel[f][known].to_numpy()[rows] for f in FIELDS]
        traded = np.isfinite(columns[3])
        days = cast("pd.DatetimeIndex", panel["close"].index)[rows][traded].date
        values = [column[traded].tolist() for column in columns]
        bars = [
            Bar(date=d, open=o, high=h, low=lo, close=c, volume=int(v))
            for d, o, h, lo, c, v in zip(days, *values, strict=True)
        ]
        if not bars:
            raise ToolError(f"There are no prices for {known} in that date range.")
        return bars, self.meta()

    def raw_closes(
        self, symbols: list[str], start: date | None = None, end: date | None = None
    ) -> pd.DataFrame:
        return self.panel(symbols, start, end)["close"]

    def share_actions(self, symbols: list[str], start: date, end: date) -> list[ShareAction]:
        return []

    def panel(
        self, symbols: list[str], start: date | None = None, end: date | None = None
    ) -> Panel:
        full = self._panel()
        known = self._known(symbols, full["close"])
        rows = _between(full["close"].index, start, end)
        # All five frames share one index and one column order, so look both up once.
        places = full["close"].columns.get_indexer(pd.Index(known))
        index, columns = full["close"].index[rows], full["close"].columns[places]
        return {
            f: pd.DataFrame(full[f].to_numpy()[rows][:, places], index=index, columns=columns)
            for f in FIELDS
        }


def _between(index: pd.Index[Any], start: date | None, end: date | None) -> slice:
    lo = 0 if start is None else int(index.searchsorted(pd.Timestamp(start), side="left"))
    hi = len(index) if end is None else int(index.searchsorted(pd.Timestamp(end), side="right"))
    return slice(lo, hi)


# Invented companies. None of these is a listed stock.
_DEMO: dict[str, tuple[tuple[str, str], ...]] = {
    "IT": (
        ("ZELQORA", "Zelqora Systems"),
        ("NIMBRASK", "Nimbrask Software"),
        ("QUOVANTA", "Quovanta Technologies"),
        ("BYTAVEL", "Bytavel Digital"),
        ("CORVEXA", "Corvexa Infotech"),
    ),
    "Banks": (
        ("VAULTORA", "Vaultora Bank"),
        ("KOSHARYA", "Kosharya Bank"),
        ("TIJOREX", "Tijorex Bank"),
        ("LENDARA", "Lendara Bank"),
        ("NIVESHKA", "Niveshka Bank"),
    ),
    "Energy": (
        ("URJAVON", "Urjavon Power"),
        ("HELIOQAN", "Helioqan Renewables"),
        ("PETRAVIK", "Petravik Oil"),
        ("VIDYUTEX", "Vidyutex Grid"),
        ("JOLTARA", "Joltara Energy"),
    ),
    "Pharma": (
        ("AUSHVERA", "Aushvera Labs"),
        ("CURIQON", "Curiqon Pharma"),
        ("MEDRAVOX", "Medravox Remedies"),
        ("SANJIVEX", "Sanjivex Biotech"),
        ("VAXOLIN", "Vaxolin Sciences"),
    ),
    "Auto": (
        ("CHAKRAVO", "Chakravo Motors"),
        ("TORQUELL", "Torquell Auto"),
        ("VAHANIX", "Vahanix Vehicles"),
        ("GADITRON", "Gaditron Mobility"),
        ("MOTORVIK", "Motorvik Components"),
    ),
    "FMCG": (
        ("SWADORA", "Swadora Foods"),
        ("MASALYN", "Masalyn Consumer"),
        ("RASOVIA", "Rasovia Beverages"),
        ("GHARNITY", "Gharnity Home Care"),
        ("CHAIPURA", "Chaipura Tea"),
    ),
    "Metals": (
        ("LOHTARA", "Lohtara Steel"),
        ("TAMREXA", "Tamrexa Copper"),
        ("DHATUVIK", "Dhatuvik Alloys"),
        ("FERROVALE", "Ferrovale Mining"),
        ("ISPATRON", "Ispatron Metals"),
    ),
    "Infra": (
        ("SETUVANTA", "Setuvanta Bridges"),
        ("MARGEXA", "Margexa Highways"),
        ("NIRMANOX", "Nirmanox Construction"),
        ("GIRDORA", "Girdora Cement"),
        ("BANDHARK", "Bandhark Ports"),
    ),
}

_EPOCH = date(2022, 1, 3)
BSE = "BSE:"
_TICK = 0.05


class SyntheticProvider(_FrameProvider):
    """Made-up companies with made-up prices, the same on every run for a given seed.

    Returns are a market move, a sector move and the stock's own noise. There is no planted edge,
    so a strategy that looks good here is luck. Prices are always built from a fixed first day, so
    a past day keeps its price when a new session is added.
    """

    name = "synthetic"
    synthetic = True

    def __init__(
        self,
        seed: int = 7,
        end: date | None = None,
        years: int = 3,
        calendar: SessionCalendar | None = None,
    ) -> None:
        self._seed = seed
        self._end = end
        self._years = years
        self._calendar = calendar or SessionCalendar(assume_weekdays=True)
        self._lock = threading.Lock()
        self._cached: tuple[date, Panel] | None = None
        self._instruments = [
            Instrument(symbol=symbol, name=f"{name} (demo)", sector=sector)
            for sector, members in _DEMO.items()
            for symbol, name in members
        ]

    def instruments(self) -> list[Instrument]:
        return list(self._instruments)

    def bse_listings(self) -> list[Instrument]:
        """The same companies on BSE."""
        return [
            i.model_copy(update={"symbol": BSE + i.symbol, "exchange": "BSE"})
            for i in self._instruments
        ]

    def meta(self) -> DataMeta:
        return DataMeta(
            source="Synthetic demo prices",
            as_of=self.last_session(),
            adjusted=True,
            synthetic=True,
            issues=["These companies and prices are made up."],
        )

    def _panel(self) -> Panel:
        end = self._end or self._calendar.last_completed_session()
        cached = self._cached
        if cached is None or cached[0] != end:
            with self._lock:
                cached = self._cached
                if cached is None or cached[0] != end:
                    cached = self._cached = (end, self._generate(end))
        return cached[1]

    def _generate(self, end: date) -> Panel:
        days = list(self._calendar.sessions(_EPOCH, end))
        start = end - timedelta(days=round(365.25 * self._years))
        if not days or start < _EPOCH:
            raise ValueError(f"synthetic prices start on {_EPOCH}; pick a later end or fewer years")
        t, n = len(days), len(self._instruments)
        sector_ids = pd.factorize(np.array([i.sector for i in self._instruments]))[0]
        k = int(sector_ids.max()) + 1

        # One stream per ingredient, filled day by day, so more days never change earlier ones.
        streams = [np.random.default_rng([self._seed, i]) for i in range(7)]
        traits = streams[0]
        beta = traits.uniform(0.6, 1.4, n)
        own_vol = traits.uniform(0.008, 0.018, n)
        first_price = np.exp(traits.uniform(np.log(80), np.log(2500), n))
        base_volume = np.exp(traits.uniform(np.log(2e5), np.log(5e6), n))

        market = 0.0003 + 0.008 * streams[1].standard_normal((t, 1))
        sector = 0.005 * streams[2].standard_normal((t, k))
        own = own_vol * streams[3].standard_normal((t, n))
        returns = np.clip(beta * market + sector[:, sector_ids] + own, -0.19, 0.19)
        close = first_price * np.exp(np.cumsum(np.log1p(returns), axis=0))
        previous = np.vstack([first_price, close[:-1]])

        open_ = previous * (1.0 + 0.003 * streams[4].standard_normal((t, n)))
        reach = np.abs(streams[5].standard_normal((t, n, 2))) * 0.006
        open_, close = _to_tick(open_), _to_tick(close)
        high = _to_tick(np.maximum(open_, close) * (1.0 + reach[..., 0]))
        low = _to_tick(np.minimum(open_, close) * (1.0 - reach[..., 1]))
        busy = 0.35 * streams[6].standard_normal((t, n)) + 12.0 * np.abs(returns)
        volume = np.rint(base_volume * np.exp(busy))

        # On BSE a whole day stands a few ticks away, on a small part of the shares. Bars keep
        # their shape, and a stream of its own leaves the NSE prices as they were.
        apart = np.random.default_rng([self._seed, 7]).standard_normal((t, n))
        apart *= np.maximum(0.0002 * close, _TICK)
        bse = [
            np.maximum(_to_tick(a + np.minimum(apart, low * 0.01)), _TICK)
            for a in (open_, high, low, close)
        ]

        index = pd.DatetimeIndex(days)
        keep = _between(index, start, None)
        symbols = [i.symbol for i in [*self._instruments, *self.bse_listings()]]
        nse = (open_, high, low, close, volume)
        both = [np.hstack(pair) for pair in zip(nse, (*bse, np.rint(volume * 0.05)), strict=True)]
        arrays = zip(FIELDS, both, strict=True)
        return {
            f: pd.DataFrame(a[keep], index=index[keep], columns=pd.Index(symbols))
            for f, a in arrays
        }


def _to_tick(prices: np.ndarray) -> np.ndarray:
    ticks = np.maximum(np.rint(prices / _TICK), 1.0)
    return cast("np.ndarray", np.round(ticks * _TICK, 2))


def instruments_csv(paths: DataPaths) -> Path:
    """The instrument list beside the prices, which holds the names and sectors."""
    folder: Path = paths.reference
    return folder / "instruments.csv"


class BhavcopyProvider(_FrameProvider):
    """Reads NSE end-of-day files already loaded into the ``oq_data`` Parquet store.

    Prices are back-adjusted for the corporate actions in the store, apart from ``raw_closes``,
    which paper trading uses. If none are loaded, the meta says the prices are not adjusted. NSE's
    price file has no company name or sector, so both are blank until ``instruments_csv`` is
    there. Only the EQ series is read.
    """

    name = "bhavcopy"
    synthetic = False

    def __init__(
        self,
        paths: DataPaths | Path | str | None = None,
        calendar: SessionCalendar | None = None,
    ) -> None:
        self._paths = paths if isinstance(paths, DataPaths) else get_paths(paths)
        self._calendar = calendar or SessionCalendar()
        self._lock = threading.Lock()
        self._cached: _Loaded | None = None

    def instruments(self) -> list[Instrument]:
        """Stocks that traded in the newest session. Older bars of others can still be read."""
        close = self._panel()["close"]
        isins, details = self._load()[2], self._load()[6]
        out = []
        for symbol in close.columns[np.isfinite(close.to_numpy()[-1])]:
            name, sector = details.get(symbol, ("", ""))
            out.append(
                Instrument(symbol=symbol, name=name, sector=sector, isin=isins.get(symbol) or None)
            )
        return out

    def raw_closes(
        self, symbols: list[str], start: date | None = None, end: date | None = None
    ) -> pd.DataFrame:
        raw = self._load()[4]
        known = self._known(symbols, raw)
        return raw.iloc[_between(raw.index, start, end)][known]

    def share_actions(self, symbols: list[str], start: date, end: date) -> list[ShareAction]:
        wanted = set(symbols)
        found = [a for a in self._load()[5] if a.symbol in wanted and start <= a.ex_date <= end]
        return sorted(found, key=lambda a: a.ex_date)

    def meta(self) -> DataMeta:
        adjusted = self._load()[3]
        issues = [] if adjusted else ["No corporate actions are loaded, so splits show as jumps."]
        return DataMeta(
            source="NSE bhavcopy (local store)",
            as_of=self.last_session(),
            adjusted=adjusted,
            synthetic=False,
            issues=issues,
        )

    def bars(
        self, symbol: str, start: date | None = None, end: date | None = None
    ) -> tuple[list[Bar], DataMeta]:
        bars, meta = super().bars(symbol, start, end)
        found = Counter(issue.kind for issue in check_bars(bars, self._calendar))
        meta.issues += [f"{n} x {kind.replace('_', ' ')}" for kind, n in found.items()]
        return bars, meta

    def _panel(self) -> Panel:
        return self._load()[1]

    def _stamp(self) -> _Stamp:
        files = [*sorted(self._paths.eod_equity.glob("year=*/data.parquet"))]
        if not files:
            raise ToolError(
                "No NSE prices are loaded yet, so there is nothing to show. "
                "Whoever runs this server can load them."
            )
        also = (self._paths.corporate_actions, instruments_csv(self._paths))
        files += [file for file in also if file.exists()]
        stats = [(str(f), f.stat()) for f in files]
        return tuple((name, s.st_mtime_ns, s.st_size) for name, s in stats)

    def _load(self) -> _Loaded:
        stamp = self._stamp()
        cached = self._cached
        if cached is None or cached[0] != stamp:
            with self._lock:
                cached = self._cached
                if cached is None or cached[0] != stamp:
                    cached = self._cached = (stamp, *self._read())
        return cached

    def _read(self) -> _Read:
        long = storage.read_prices(paths=self._paths)
        actions = corporate_actions.load_actions(paths=self._paths)
        adjusted = not actions.empty
        traded = long
        long = _adjusted(long, actions)
        long = long.dropna(subset=["open", "high", "low", "close"])
        if long.empty:
            raise ToolError("The price store has no rows for the EQ series.")
        long["date"] = pd.to_datetime(long["date"]).dt.normalize()
        long["volume"] = long["volume"].astype("Float64").fillna(0.0).astype(float)
        long = long.drop_duplicates(["date", "symbol"], keep="last")
        wide = long.pivot(index="date", columns="symbol", values=list(FIELDS)).sort_index()
        panel = {f: cast("pd.DataFrame", wide[f]).astype(float) for f in FIELDS}
        newest = long.sort_values("date").drop_duplicates("symbol", keep="last")
        isins = dict(zip(newest["symbol"], newest["isin"].fillna(""), strict=True))
        traded = traded.dropna(subset=["open", "high", "low", "close"])
        traded = traded.assign(date=pd.to_datetime(traded["date"]).dt.normalize())
        traded = traded.drop_duplicates(["date", "symbol"], keep="last")
        raw = traded.pivot(index="date", columns="symbol", values="close").sort_index()
        shares = splits_and_bonuses(actions)
        return panel, isins, adjusted, raw.astype(float), shares, _details(self._paths)


_Stamp = tuple[tuple[str, int, int], ...]
_Details = dict[str, tuple[str, str]]
# Adjusted panel, ISINs, whether it is adjusted, traded closes, splits and bonuses, details.
_Read = tuple[Panel, dict[str, str], bool, pd.DataFrame, list[ShareAction], _Details]
_Loaded = tuple[_Stamp, Panel, dict[str, str], bool, pd.DataFrame, list[ShareAction], _Details]


def _adjusted(long: pd.DataFrame, actions: pd.DataFrame) -> pd.DataFrame:
    """``long`` with the actions that have gone ex by its newest day applied."""
    if actions.empty or long.empty:
        return long
    # NSE lists a split weeks ahead, and the prices of today don't have it yet.
    actions = actions[pd.to_datetime(actions["ex_date"]) <= pd.to_datetime(long["date"]).max()]
    moved = long["symbol"].isin(set(actions["symbol"]))
    # One stock at a time: adjust_prices looks through its whole frame for each of them.
    parts = [
        corporate_actions.adjust_prices(rows, actions[actions["symbol"] == symbol])
        for symbol, rows in long[moved].groupby("symbol", sort=False)
    ]
    return pd.concat([long[~moved], *parts]) if parts else long


def _details(paths: DataPaths) -> _Details:
    """Each NSE stock's name and sector, from its newest record."""
    file = instruments_csv(paths)
    if not file.exists():
        return {}
    columns = ["exchange", "symbol", "name", "sector", "valid_from"]
    try:  # as text, because a stock may be called NA
        rows = pd.read_csv(file, usecols=columns, dtype=str, keep_default_na=False)
    except ValueError:
        raise ToolError("The list of names beside the NSE prices can't be read.") from None
    rows = rows[rows["exchange"] == "NSE"].sort_values("valid_from", kind="stable")
    names = zip(rows["name"], rows["sector"], strict=True)
    return dict(zip(rows["symbol"], names, strict=True))


def splits_and_bonuses(actions: pd.DataFrame) -> list[ShareAction]:
    """The rows of an ``oq_data`` corporate action frame that change how many shares are held."""
    rows = actions[actions["action_type"].isin(["split", "bonus"]) & (actions["ratio"] > 0)]
    return [
        ShareAction(symbol=symbol, ex_date=pd.Timestamp(day).date(), ratio=ratio)
        for symbol, day, ratio in zip(rows["symbol"], rows["ex_date"], rows["ratio"], strict=True)
    ]


class Mover(BaseModel):
    symbol: str
    name: str
    close: float
    change_pct: float
    spark: list[float]


class Breadth(BaseModel):
    advances: int = 0
    declines: int = 0
    unchanged: int = 0


class SectorChange(BaseModel):
    sector: str
    change_pct: float
    members: int


class Movers(BaseModel):
    gainers: list[Mover]
    losers: list[Mover]


class IndexPoint(BaseModel):
    date: date
    value: float


class IndexSeries(BaseModel):
    name: str = "Equal-weight universe"
    points: list[IndexPoint]


class OverviewData(BaseModel):
    """The market on its newest session. Changes are in percent."""

    meta: DataMeta
    breadth: Breadth
    sectors: list[SectorChange]
    movers: Movers
    index: IndexSeries


def daily_moves(close: np.ndarray) -> np.ndarray:
    """Each stock's move from one session to the next, a fraction. NaN if a price is missing."""
    with np.errstate(divide="ignore", invalid="ignore"):
        moves = close[1:] / close[:-1] - 1.0
    moves[~np.isfinite(moves)] = np.nan
    return cast("np.ndarray", moves)


def index_level(moves: np.ndarray) -> np.ndarray:
    """An equal-weight index from ``daily_moves``: 100 on the first session."""
    counts = np.isfinite(moves).sum(axis=1)
    daily = np.divide(np.nansum(moves, axis=1), counts, out=np.zeros(len(moves)), where=counts > 0)
    return cast("np.ndarray", 100.0 * np.cumprod(np.r_[1.0, 1.0 + daily]))


def market_overview(
    provider: MarketDataProvider, *, top: int = 5, sessions: int = 252
) -> OverviewData:
    """Breadth, sector moves, top movers and an equal-weight index over ``sessions``."""
    instruments = provider.instruments()
    meta = provider.meta()
    since = provider.last_session() - timedelta(days=round(sessions * 1.6))
    frame = provider.panel([i.symbol for i in instruments], start=since)["close"]
    frame = frame.iloc[-(sessions + 1) :]
    close = frame.to_numpy(dtype=float)
    moves = daily_moves(close)
    change = moves[-1] * 100.0 if len(moves) else np.full(len(instruments), np.nan)
    if not np.isfinite(change).any():
        meta.issues.append("There is no earlier session to compare with.")

    level = index_level(moves)
    points = [
        IndexPoint(date=d, value=round(v, 2))
        for d, v in zip(cast("pd.DatetimeIndex", frame.index).date, level.tolist(), strict=True)
    ]

    by_sector: dict[str, list[float]] = {}
    for instrument, move in zip(instruments, change.tolist(), strict=True):
        if instrument.sector and np.isfinite(move):
            by_sector.setdefault(instrument.sector, []).append(move)
    sectors = [
        SectorChange(sector=s, change_pct=round(sum(v) / len(v), 2), members=len(v))
        for s, v in by_sector.items()
    ]

    def mover(i: int) -> Mover:
        spark = close[-20:, i]
        return Mover(
            symbol=instruments[i].symbol,
            name=instruments[i].name,
            close=round(float(close[-1, i]), 2),
            change_pct=round(float(change[i]), 2),
            spark=np.round(spark[np.isfinite(spark)], 2).tolist(),
        )

    order = np.argsort(change, kind="stable")[: int(np.isfinite(change).sum())]
    up = [i for i in order[::-1] if change[i] > 0][:top]
    down = [i for i in order if change[i] < 0][:top]
    return OverviewData(
        meta=meta,
        breadth=Breadth(
            advances=int((change > 0).sum()),
            declines=int((change < 0).sum()),
            unchanged=int((change == 0).sum()),
        ),
        sectors=sorted(sectors, key=lambda s: -s.change_pct),
        movers=Movers(gainers=[mover(i) for i in up], losers=[mover(i) for i in down]),
        index=IndexSeries(points=points),
    )


__all__ = [
    "FIELDS",
    "Bar",
    "BhavcopyProvider",
    "DataMeta",
    "Instrument",
    "MarketDataProvider",
    "OverviewData",
    "ShareAction",
    "SyntheticProvider",
    "UnknownSymbol",
    "daily_moves",
    "index_level",
    "instruments_csv",
    "listings",
    "market_overview",
    "splits_and_bonuses",
]
