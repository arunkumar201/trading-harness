"""Input data: a small typed interface, strict checks and a stable fingerprint.

The package never downloads prices. The caller passes a ``MarketData`` built from any source.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from .types import DataKind

BAR_COLUMNS = ("instrument_id", "session", "open", "high", "low", "close", "volume")
MEMBER_COLUMNS = ("instrument_id", "start", "end")
DELISTING_COLUMNS = ("instrument_id", "last_session", "terminal_price")
_PRICES = ["open", "high", "low", "close"]
_ID = re.compile(r"(NSE|BSE):[A-Z0-9&_-]{1,32}")

# Indian indexes and universes lose more members than this every year, so a long history that
# loses fewer was probably built from today's list.
MIN_YEARLY_LEAVERS = 0.02

# A listed stock may be missing for this many sessions at the end of the data (a suspension)
# before we demand a delisting record for it.
MAX_TRAILING_GAP = 10


class DataQualityError(ValueError):
    """The input data is wrong in a way that would corrupt training or tests."""


class SurvivorshipError(DataQualityError):
    """A stock disappears from the data and nothing says what happened to it."""


def _frame(rows: pd.DataFrame, columns: tuple[str, ...], label: str) -> pd.DataFrame:
    missing = [c for c in columns if c not in rows.columns]
    if missing:
        raise DataQualityError(f"{label} is missing columns {missing}")
    return rows.loc[:, list(columns)].copy()


@dataclass(frozen=True)
class MarketData:
    """Daily bars plus the facts needed to avoid survivorship bias.

    bars: one row per stock and session. Prices and volume must be adjusted for splits and
        bonuses, so that a split does not look like a crash.
    members: the point-in-time universe. ``end`` is the last session in the universe, or NaT.
        It must include stocks that later left or were delisted.
    delistings: ``terminal_price`` is what a holder got per share on the bars' adjusted scale,
        or NaN if unknown.
    suspended: stocks the source knows are suspended now, so a long gap at the end is expected.
    """

    bars: pd.DataFrame
    members: pd.DataFrame
    kind: DataKind
    source: str
    point_in_time_universe: bool
    delistings: pd.DataFrame = field(
        default_factory=lambda: pd.DataFrame(columns=list(DELISTING_COLUMNS))
    )
    suspended: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        bars = _frame(self.bars, BAR_COLUMNS, "bars")
        members = _frame(self.members, MEMBER_COLUMNS, "members")
        gone = _frame(self.delistings, DELISTING_COLUMNS, "delistings")
        bars["session"] = pd.to_datetime(bars["session"]).astype("datetime64[ns]")
        for column in ("start", "end"):
            members[column] = pd.to_datetime(members[column]).astype("datetime64[ns]")
        gone["last_session"] = pd.to_datetime(gone["last_session"]).astype("datetime64[ns]")
        gone["terminal_price"] = gone["terminal_price"].astype("float64")
        for frame in (bars, members, gone):
            frame["instrument_id"] = frame["instrument_id"].astype(str).astype(object)
        for column in (*_PRICES, "volume"):
            bars[column] = bars[column].astype("float64")
        object.__setattr__(
            self, "bars", bars.sort_values(["instrument_id", "session"], ignore_index=True)
        )
        object.__setattr__(
            self, "members", members.sort_values(["instrument_id", "start"], ignore_index=True)
        )
        object.__setattr__(self, "delistings", gone.sort_values("instrument_id", ignore_index=True))
        self._check()

    def _check(self) -> None:
        bars = self.bars
        if bars.empty:
            raise DataQualityError("bars is empty")
        bad = [i for i in bars["instrument_id"].unique() if not _ID.fullmatch(i)]
        if bad:
            raise DataQualityError(f"instrument ids must look like NSE:RELIANCE, got {bad[:3]}")
        if bars.duplicated(["instrument_id", "session"]).any():
            raise DataQualityError("bars has two rows for the same stock and session")
        if (
            bars["session"].isna().any()
            or (bars["session"] != bars["session"].dt.normalize()).any()
        ):
            raise DataQualityError("session must be a plain date without a time")
        prices = bars[_PRICES].to_numpy()
        if not np.isfinite(prices).all() or (prices <= 0).any():
            raise DataQualityError("prices must be finite and above zero")
        volume = bars["volume"].to_numpy()
        if not np.isfinite(volume).all() or (volume < 0).any():
            raise DataQualityError("volume must be finite and not negative")
        tolerance = 1e-6 * bars["close"]
        if (
            (bars["high"] + tolerance < bars[["open", "close", "low"]].max(axis=1))
            | (bars["low"] - tolerance > bars[["open", "close"]].min(axis=1))
        ).any():
            raise DataQualityError("a bar has a high or low that does not contain open and close")
        if self.delistings["instrument_id"].duplicated().any():
            raise DataQualityError("a stock has two delisting records")
        if (self.delistings["terminal_price"] < 0).any():
            raise DataQualityError("terminal_price must not be negative")
        if (self.members["end"] < self.members["start"]).any():
            raise DataQualityError("a membership ends before it starts")
        self._check_disappearances()
        self._check_members_have_prices()

    def _check_members_have_prices(self) -> None:
        first, last = self.sessions[0], self.sessions[-1]
        # Members who join after the data ends, or left before it starts, need no prices.
        in_window = (self.members["start"] <= last) & ~(self.members["end"] < first)
        priced = set(self.bars["instrument_id"])
        missing = sorted(
            set(self.members.loc[in_window, "instrument_id"]) - priced - self.suspended
        )
        if missing:
            raise SurvivorshipError(
                f"{len(missing)} universe members have no price rows, for example "
                f"{missing[:3]}. Add their prices; do not drop them"
            )

    def _check_disappearances(self) -> None:
        sessions = self.sessions
        last = self.bars.groupby("instrument_id")["session"].max()
        # Bars without volume are not trades. A stock that never traded counts from its first bar.
        traded = self.bars[self.bars["volume"] > 0].groupby("instrument_id")["session"].max()
        traded = traded.reindex(last.index).fillna(
            self.bars.groupby("instrument_id")["session"].min()
        )
        gone = self.delistings.set_index("instrument_id")["last_session"]
        late = last.reindex(gone.index) > gone
        if late.any():
            raise DataQualityError(f"{late.idxmax()} has bars after its delisting date")
        cutoff = sessions[max(0, len(sessions) - 1 - MAX_TRAILING_GAP)]
        silent = sorted(set(traded[traded < cutoff].index) - set(gone.index) - self.suspended)
        if silent:
            raise SurvivorshipError(
                f"{len(silent)} stocks stop trading without a delisting record, "
                f"for example {silent[:3]}. Add them to delistings; do not drop them"
            )

    @property
    def sessions(self) -> pd.DatetimeIndex:
        """Every session on which at least one stock traded, in order."""
        return pd.DatetimeIndex(np.sort(self.bars["session"].unique()))

    def truncated(self, as_of: date) -> MarketData:
        """What was knowable after the close of ``as_of``. Later facts are removed, not masked."""
        cut = pd.Timestamp(as_of)
        members = self.members[self.members["start"] <= cut].copy()
        members.loc[members["end"] >= cut, "end"] = pd.NaT
        return MarketData(
            bars=self.bars[self.bars["session"] <= cut],
            members=members,
            delistings=self.delistings[self.delistings["last_session"] < cut],
            kind=self.kind,
            source=self.source,
            point_in_time_universe=self.point_in_time_universe,
            # The full data already passed the check, so a gap at the cut is a known suspension.
            suspended=frozenset(self.bars["instrument_id"].unique()),
        )

    def fingerprint(self) -> str:
        """SHA-256 over the exact values, independent of row order in the input."""
        digest = hashlib.sha256()
        digest.update(f"{self.kind}|{self.source}|{self.point_in_time_universe}".encode())
        for frame in (self.bars, self.members, self.delistings):
            for column in frame.columns:
                digest.update(f"|{column}:{len(frame)}|".encode())
                values = frame[column]
                if values.dtype == object:
                    digest.update("\n".join(values).encode())
                elif values.dtype.kind == "M":
                    digest.update(values.to_numpy().astype("<i8").tobytes())
                else:
                    digest.update(values.to_numpy().astype("<f8").tobytes())
        return digest.hexdigest()

    def membership(self, keys: pd.DataFrame) -> np.ndarray:
        """True where a (instrument_id, session) row was in the universe on that session."""
        result = np.zeros(len(keys), dtype=bool)
        rows = keys.groupby("instrument_id", sort=False).indices
        when = keys["session"].to_numpy()
        columns = (self.members[c].tolist() for c in MEMBER_COLUMNS)
        for instrument, start, end in zip(*columns, strict=True):
            at = rows.get(instrument)
            if at is None:
                continue
            inside = when[at] >= np.datetime64(start)
            if not pd.isna(end):
                inside &= when[at] <= np.datetime64(end)
            result[at] |= inside
        return result

    def survivorship_warning(self) -> str | None:
        """A reason to distrust the universe, or None."""
        if not self.point_in_time_universe:
            return "the source does not provide a point-in-time universe"
        years = len(self.sessions) / 250
        left = set(self.members.loc[self.members["end"].notna(), "instrument_id"])
        left |= set(self.delistings["instrument_id"])
        names = int(self.members["instrument_id"].nunique())
        if years >= 2 and names >= 50 and len(left) < MIN_YEARLY_LEAVERS * names * years:
            return (
                f"only {len(left)} of {names} stocks left over {years:.1f} years; this looks biased"
            )
        return None
