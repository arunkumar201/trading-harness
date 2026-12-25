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

# An overnight move this large, in both open and close, is what an unadjusted split or bonus
# looks like. Ordinary circuit limits are 20% or less.
MAX_OVERNIGHT_RATIO = 1 / 0.6

# A listed stock may be missing for this many sessions at the end of the data (a suspension)
# before we demand a delisting record for it.
MAX_TRAILING_GAP = 10


class DataQualityError(ValueError):
    """The input data is wrong in a way that would corrupt training or tests."""


class NotEnoughHistory(ValueError):
    """There are too few sessions to train and test. A horizon like that counts as failed."""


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
        bonuses, so that a split does not look like a crash. Rows without volume are removed:
        nobody traded at those prices.
    members: the point-in-time universe. ``end`` is the last session in the universe, or NaT.
        It must include stocks that later left or were delisted.
    delistings: ``terminal_price`` is what a holder got per share on the bars' adjusted scale,
        or NaN if unknown.
    suspended: stocks the source knows are suspended now, so a long gap at the end is expected.
    calendar: the exchange's trading dates, including special sessions. Required for real data.
        It may run past the newest bar.
    real_moves: (instrument_id, date) of very large overnight moves you have checked are real.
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
    calendar: pd.DatetimeIndex | None = None
    real_moves: frozenset[tuple[str, date]] = frozenset()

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
        if self.calendar is not None:
            days = pd.DatetimeIndex(pd.to_datetime(list(self.calendar))).astype("datetime64[ns]")
            object.__setattr__(self, "calendar", days.unique().sort_values())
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
        # From here on every bar is a real trade, so a placeholder cannot create a session.
        bars = bars[bars["volume"] > 0].reset_index(drop=True)
        if bars.empty:
            raise DataQualityError("no bar has any volume")
        object.__setattr__(self, "bars", bars)
        self._check_calendar()
        self._check_unadjusted()
        if self.delistings["instrument_id"].duplicated().any():
            raise DataQualityError("a stock has two delisting records")
        if (self.delistings["terminal_price"] < 0).any():
            raise DataQualityError("terminal_price must not be negative")
        if (self.members["end"] < self.members["start"]).any():
            raise DataQualityError("a membership ends before it starts")
        self._check_disappearances()
        self._check_members_have_prices()

    def _members_in_data(self) -> pd.DataFrame:
        """Memberships that overlap the bars. Others need no prices and say nothing about bias."""
        first, last = self.sessions[0], self.sessions[-1]
        return self.members[(self.members["start"] <= last) & ~(self.members["end"] < first)]

    def _check_members_have_prices(self) -> None:
        priced = set(self.bars["instrument_id"])
        missing = sorted(set(self._members_in_data()["instrument_id"]) - priced - self.suspended)
        if missing:
            raise SurvivorshipError(
                f"{len(missing)} universe members have no price rows, for example "
                f"{missing[:3]}. Add their prices; do not drop them"
            )

    def _check_disappearances(self) -> None:
        sessions = self.sessions
        last = self.bars.groupby("instrument_id")["session"].max()
        gone = self.delistings.set_index("instrument_id")["last_session"]
        late = last.reindex(gone.index) > gone
        if late.any():
            raise DataQualityError(f"{late.idxmax()} has bars after its delisting date")
        cutoff = sessions[max(0, len(sessions) - 1 - MAX_TRAILING_GAP)]
        silent = sorted(set(last[last < cutoff].index) - set(gone.index) - self.suspended)
        if silent:
            raise SurvivorshipError(
                f"{len(silent)} stocks stop trading without a delisting record, "
                f"for example {silent[:3]}. Add them to delistings; do not drop them"
            )

    def _check_calendar(self) -> None:
        if self.calendar is None:
            if self.kind is DataKind.REAL:
                raise DataQualityError("real data needs the exchange's session calendar")
            return
        traded = pd.DatetimeIndex(np.sort(self.bars["session"].unique()))
        closed = traded.difference(self.calendar)
        if len(closed):
            raise DataQualityError(
                f"bars trade on {len(closed)} dates that are not in the calendar, "
                f"for example {closed[0].date()}"
            )
        missing = self.sessions.difference(traded)
        if len(missing):
            raise DataQualityError(
                f"{len(missing)} calendar sessions have no bars at all, "
                f"for example {missing[0].date()}"
            )

    def _check_unadjusted(self) -> None:
        bars = self.bars
        sessions = self.sessions
        at = sessions.get_indexer(pd.DatetimeIndex(bars["session"]))
        same = (bars["instrument_id"] == bars["instrument_id"].shift()).to_numpy()
        next_day = same & (at == np.roll(at, 1) + 1)
        previous = bars["close"].shift().to_numpy()
        ratios = bars[["open", "close"]].to_numpy() / previous[:, None]
        jumped = (ratios >= MAX_OVERNIGHT_RATIO).all(axis=1)
        jumped |= (ratios <= 1 / MAX_OVERNIGHT_RATIO).all(axis=1)
        suspects = bars.loc[next_day & jumped, ["instrument_id", "session"]]
        unexplained = [
            (name, day.date())
            for name, day in zip(suspects["instrument_id"], suspects["session"], strict=True)
            if (name, day.date()) not in self.real_moves
        ]
        if unexplained:
            name, day = unexplained[0]
            raise DataQualityError(
                f"{len(unexplained)} overnight moves look like an unadjusted split or bonus, "
                f"for example {name} on {day}. Adjust the prices, or list real moves in real_moves"
            )

    @property
    def sessions(self) -> pd.DatetimeIndex:
        """Exchange sessions covered by the bars, in order."""
        traded = pd.DatetimeIndex(np.sort(self.bars["session"].unique()))
        if self.calendar is None:
            return traded
        return self.calendar[(self.calendar >= traded[0]) & (self.calendar <= traded[-1])]

    def next_session(self, after: date) -> date | None:
        """The first calendar date after ``after``, or None if the calendar does not say."""
        if self.calendar is None:
            return None
        later = self.calendar[self.calendar > pd.Timestamp(after)]
        return later[0].date() if len(later) else None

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
            suspended=self.suspended | frozenset(self.bars["instrument_id"].unique()),
            calendar=self.calendar,
            real_moves=self.real_moves,
        )

    def fingerprint(self) -> str:
        """SHA-256 over the exact values, independent of row order in the input."""
        digest = hashlib.sha256()
        digest.update(f"{self.kind}|{self.source}|{self.point_in_time_universe}".encode())
        digest.update(f"|calendar:{list(self.sessions.asi8)}|".encode())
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

    def members_on(self, session: pd.Timestamp) -> pd.Index:
        """The universe of one session, in order, with or without a trade."""
        names = sorted(self.members["instrument_id"].unique())
        keys = pd.DataFrame({"instrument_id": names, "session": session})
        listed = [n for n, inside in zip(names, self.membership(keys), strict=True) if inside]
        found: pd.Index = pd.Index(listed, name="instrument_id")
        return found

    def survivorship_warning(self) -> str | None:
        """A reason to distrust the universe, or None."""
        if not self.point_in_time_universe:
            return "the source does not provide a point-in-time universe"
        years = len(self.sessions) / 250
        first, last = self.sessions[0], self.sessions[-1]
        members = self._members_in_data()
        names = int(members["instrument_id"].nunique())
        # Only leaving inside the data counts. A future end date is how some sources say "still in".
        delisted = self.delistings[self.delistings["last_session"].between(first, last)]
        left = set(members.loc[members["end"] < last, "instrument_id"])
        left |= set(delisted["instrument_id"]) & set(members["instrument_id"])
        if years >= 2 and names >= 50 and len(left) < MIN_YEARLY_LEAVERS * names * years:
            return (
                f"only {len(left)} of {names} stocks left over {years:.1f} years; this looks biased"
            )
        return None
