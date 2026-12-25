"""Keeps one up-to-date analysis per instrument. No I/O, no clock of its own, no AI.

``load`` gives an instrument its finished daily bars. ``on_quote`` folds in a price in constant
time. ``view`` works out the analysis when someone asks for it.
"""

from __future__ import annotations

import math
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime

import pandas as pd
from dsa_analysis.candlestick_patterns import (
    PATTERN_CATALOG,
    detect_candlestick_patterns,
    select_report_patterns,
)
from harness.calendar import IST
from harness.market import Bar
from harness.tools import ToolError
from oq_core.calendar import NSE_CLOSE, NSE_OPEN

from harness_analysis import score as scoring
from harness_analysis.daily import MIN_BARS, DailyState, DailyValues
from harness_analysis.types import (
    Analysis,
    Basis,
    Check,
    Event,
    EventKind,
    Intraday,
    LiveQuote,
    Macd,
    Pattern,
    Quality,
    Rsi,
    Status,
    Technicals,
    Volume,
)

SESSION_MINUTES = (NSE_CLOSE.hour - NSE_OPEN.hour) * 60 + NSE_CLOSE.minute - NSE_OPEN.minute
HISTORY_LIMIT = 400
AFTER_CLOSE_MINUTES = 10  # the closing auction prints a price just after 15:30
OPENING_MINUTES = 15
RVOL_AFTER_MINUTES = 5
SURGE_RATIO = 2.0
MAX_GAP_DAYS = 5  # a longer gap before today's prices is more than a holiday weekend


@dataclass(slots=True)
class _Ema:
    period: int
    value: float = 0.0
    count: int = 0

    def add(self, x: float) -> None:
        self.value = x if not self.count else self.value + (x - self.value) * 2 / (self.period + 1)
        self.count += 1

    def read(self) -> float | None:
        return self.value if self.count >= self.period else None


@dataclass(slots=True)
class _Day:
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int

    def bar(self) -> Bar:
        return Bar(
            date=self.date,
            open=self.open,
            high=self.high,
            low=self.low,
            close=self.close,
            volume=self.volume,
        )


@dataclass(slots=True)
class _Book:
    history: list[Bar]
    day: _Day
    state: DailyState | None
    profile: Sequence[float] | None
    synthetic: bool
    adjusted: bool
    # Everything below is about the live session.
    live: bool = False
    joined: datetime | None = None  # set when today's first price came after the open
    volume_gap: int = 0  # recent days whose traded volume is short, so "usual" can't be trusted
    price_jump: bool = False
    price_time: datetime | None = None
    order: tuple[datetime, int] | None = None
    received: float = 0.0
    minute: float = 0.0
    vwap_value: float = 0.0
    vwap_shares: int = 0
    opening: tuple[float, float] | None = None
    ema9: _Ema = field(default_factory=lambda: _Ema(9))
    ema21: _Ema = field(default_factory=lambda: _Ema(21))
    # What was true when the last minute ended, to report changes once.
    signal: scoring.Signal | None = None
    above_ma20: bool | None = None
    broke_out: bool = False
    surged: bool = False
    patterns: list[Pattern] | None = None
    changes: int = 0  # goes up once a price is folded in
    view: tuple[int, Analysis] | None = None  # the newest one, and ``changes`` when it was made


class LiveAnalysisEngine:
    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        stale_after: float = 15.0,
        keep_events: int = 500,
    ) -> None:
        self._clock = clock
        self.stale_after = stale_after
        self._books: dict[str, _Book] = {}
        self.surge_ratio = SURGE_RATIO
        self.watching = True
        """Whether it looks for events. Without it, prices are still followed."""
        self._events: deque[Event] = deque(maxlen=keep_events)
        self._seq = 0
        self.rejected = 0

    def watch(self, on: bool) -> None:
        """Start or stop looking for events. What changed in between is not told afterwards."""
        self.watching = on
        for book in self._books.values():
            book.signal, book.above_ma20 = None, None

    def status_of(self, instrument: str) -> Status:
        return self._status(self._books[instrument])

    def instruments(self) -> list[str]:
        return list(self._books)

    def __contains__(self, instrument: str) -> bool:
        return instrument in self._books

    def session_of(self, instrument: str) -> date | None:
        book = self._books.get(instrument)
        return book.day.date if book else None

    def is_live(self, instrument: str) -> bool:
        book = self._books.get(instrument)
        return bool(book and book.live)

    def load(
        self,
        instrument: str,
        bars: Sequence[Bar],
        *,
        profile: Sequence[float] | None = None,
        synthetic: bool = False,
        adjusted: bool = True,
    ) -> None:
        """``bars`` are finished sessions, oldest first.

        ``profile`` is the usual number of shares traded by the end of each minute of a session,
        averaged over past days. Without it, volume is judged only on whole days.
        """
        if not bars:
            raise ValueError(f"{instrument} has no price history")
        if profile is not None and len(profile) != SESSION_MINUTES:
            raise ValueError(f"a volume profile has {SESSION_MINUTES} minutes")
        history = list(bars[-HISTORY_LIMIT:-1])
        last = bars[-1]
        self._books[instrument] = _Book(
            history=history,
            day=_Day(last.date, last.open, last.high, last.low, last.close, last.volume),
            state=DailyState.prepare(history),
            profile=profile,
            synthetic=synthetic,
            adjusted=adjusted,
            patterns=_patterns(history),  # here, not on the live path: it takes milliseconds
        )

    def on_quote(self, quote: LiveQuote) -> bool:
        """Fold in one price. False if it was not used (unknown, late, repeated or doubtful)."""
        book = self._books.get(quote.instrument)
        if book is not None and book.live and quote.quality is Quality.STALE:
            book.received = -math.inf  # the feed lost its source: not live from this moment
            return True
        minute = self._minute(quote) if book else None
        if book is None or minute is None:
            self.rejected += 1
            return False
        local = quote.ts.astimezone(IST)
        day = book.day
        if local.date() < day.date or (local.date() == day.date and not book.live):
            self.rejected += 1  # that session is already finished
            return False
        if book.order is not None and (quote.ts, quote.sequence) <= book.order:
            self.rejected += 1
            return False

        price = quote.last
        if local.date() > day.date:
            self._start_day(book, local.date(), quote, minute)
            day = book.day
        else:
            if int(minute) > int(book.minute):
                self._end_of_minute(quote.instrument, book)
            if int(minute) // 5 > int(book.minute) // 5:
                book.ema9.add(day.close)
                book.ema21.add(day.close)
            traded = max(quote.day_volume - day.volume, 0)
            book.vwap_value += price * traded
            book.vwap_shares += traded
            day.high = max(day.high, price, quote.day_high or price)
            day.low = min(day.low, price, quote.day_low or price)
            day.close = price
            day.volume = max(day.volume, quote.day_volume)
        if minute < OPENING_MINUTES and book.opening is not None:
            high, low = book.opening
            book.opening = (max(high, price), min(low, price))
        book.minute = minute
        book.order = (quote.ts, quote.sequence)
        book.price_time = quote.ts
        book.received = self._clock()
        book.synthetic = book.synthetic or quote.quality is Quality.SIMULATED
        book.price_jump = book.price_jump or quote.price_jump
        if minute >= SESSION_MINUTES:  # the closing price: no later minute will end this one
            self._end_of_minute(quote.instrument, book)
        book.changes += 1  # last: another thread may be making a view of what was there before
        return True

    def fill_patterns(self) -> None:
        """Find the candlestick patterns that a new day left open. For another thread than the
        one with the prices: it takes milliseconds for each stock."""
        for book in list(self._books.values()):
            if book.patterns is None:
                day, history = book.day.date, list(book.history)
                found = _patterns(history)
                if book.day.date == day:
                    book.patterns = found

    def view(self, instrument: str, *, patterns: bool = True) -> Analysis:
        """Without ``patterns``, those that nobody has looked for yet are left out."""
        book = self._books.get(instrument)
        if book is None:
            raise ToolError(f"There is no analysis for {instrument} yet.")
        # Only the status depends on the time. All else changes with a price or a new history.
        status, changes = self._status(book), book.changes
        if book.view is not None:
            made, view = book.view
            if made == changes and view.status == status:
                return view
        whole = patterns or book.patterns is not None
        view = self._view(instrument, book, status, patterns)
        if whole:
            book.view = changes, view
        return view

    def _view(self, instrument: str, book: _Book, status: Status, patterns: bool) -> Analysis:
        day, state = book.day, book.state
        volume = self._volume(book)
        values = state.at(day.close, day.high) if state else None
        intraday = self._intraday(book)
        technicals = self._technicals(values, volume, intraday) if values else None
        notes = []
        if values is None:
            notes.append(f"A score needs {MIN_BARS} sessions of history.")
        if not book.adjusted:
            notes.append("Prices are not adjusted for splits and bonuses.")
        if book.joined is not None:
            since = book.joined.astimezone(IST)
            notes.append(f"Prices were followed only from {since:%H:%M}, not from the open.")
        if book.live and book.history and (day.date - book.history[-1].date).days > MAX_GAP_DAYS:
            notes.append(f"History ends on {book.history[-1].date}, so changes count from then.")
        if book.price_jump:
            notes.append("The price is far from the last close: a split or a bad price?")
        if book.synthetic:
            notes.append("Made-up demo data.")
        if book.patterns is None and patterns:
            book.patterns = _patterns(book.history)
        return Analysis(
            instrument=instrument,
            status=status,
            session=day.date,
            price_time=book.price_time,
            price=day.close,
            change_pct=_round((day.close / state.previous_close - 1) * 100) if state else None,
            open=day.open,
            high=day.high,
            low=day.low,
            volume_traded=day.volume,
            volume=volume,
            intraday=intraday,
            technicals=technicals,
            patterns=book.patterns or [],
            synthetic=book.synthetic,
            notes=notes,
        )

    def events(
        self, instrument: str | None = None, *, after: int = 0, limit: int = 50
    ) -> list[Event]:
        """Newest last."""
        found = [
            e
            for e in self._events
            if e.seq > after and (instrument is None or e.instrument == instrument)
        ]
        return found[-limit:]

    # --- inside ---------------------------------------------------------------------------

    def _minute(self, quote: LiveQuote) -> float | None:
        """Minutes since 09:15 IST, or None if the quote can't be used.

        Which days are trading days is checked by the price feed, not here.
        """
        price = quote.last
        if quote.quality in (Quality.STALE, Quality.SUSPECT) or quote.ts.tzinfo is None:
            return None
        if not (math.isfinite(price) and price > 0 and quote.day_volume >= 0):
            return None
        local = quote.ts.astimezone(IST)
        opened = local.replace(hour=NSE_OPEN.hour, minute=NSE_OPEN.minute, second=0, microsecond=0)
        minute = (local - opened).total_seconds() / 60
        if not 0 <= minute <= SESSION_MINUTES + AFTER_CLOSE_MINUTES:
            return None
        return min(minute, float(SESSION_MINUTES))

    def _start_day(self, book: _Book, on: date, quote: LiveQuote, minute: float) -> None:
        price = quote.last
        # A day seen only in part (a late start, or the feed stopped) has too little volume.
        short = book.live and (book.joined is not None or book.minute < SESSION_MINUTES - 5)
        book.volume_gap = 5 if short else max(book.volume_gap - 1, 0)
        book.history.append(book.day.bar())
        del book.history[:-HISTORY_LIMIT]
        book.state = DailyState.prepare(book.history)
        book.day = _Day(
            on,
            quote.day_open or price,
            max(price, quote.day_high or price),
            min(price, quote.day_low or price),
            price,
            quote.day_volume,
        )
        # Joining late, the earlier trades are unknown: VWAP counts from here, and there is
        # no opening range or volume comparison.
        from_open = minute < 1
        book.joined = None if from_open else quote.ts
        first = quote.day_volume if from_open else 0
        book.vwap_value, book.vwap_shares = price * first, first
        book.opening = (price, price) if from_open else None
        book.price_jump = False
        book.ema9, book.ema21 = _Ema(9), _Ema(21)
        book.signal, book.above_ma20 = None, None
        book.broke_out, book.surged = False, False
        book.patterns = None
        book.live = True

    def _status(self, book: _Book) -> Status:
        if not book.live or book.minute >= SESSION_MINUTES:
            return "closed"
        if self._clock() - book.received <= self.stale_after:
            return "live"
        # Quiet after a price in the last minute means the session ended.
        return "closed" if book.minute >= SESSION_MINUTES - 1 else "stale"

    def _volume(self, book: _Book) -> Volume:
        state, day = book.state, book.day
        ratio: float | None = None
        basis: Basis = "unavailable"
        if state and state.volume5 > 0 and book.joined is None and not book.volume_gap:
            if not book.live or book.minute >= SESSION_MINUTES:
                ratio, basis = day.volume / state.volume5, "full_day"
            elif book.profile is not None and book.minute >= RVOL_AFTER_MINUTES:
                i = int(book.minute)
                before = book.profile[i - 1]
                usual = before + (book.profile[i] - before) * (book.minute - i)
                if usual > 0:
                    ratio, basis = day.volume / usual, "same_time_of_day"
        judged = None
        if ratio is not None and state:
            judged = scoring.volume_state(ratio, day.close - state.previous_close)
        return Volume(ratio=_round(ratio), basis=basis, state=judged)

    def _intraday(self, book: _Book) -> Intraday:
        if not book.live:
            return Intraday()
        opening = book.opening
        return Intraday(
            vwap=_round(book.vwap_value / book.vwap_shares) if book.vwap_shares else None,
            opening_high=opening[0] if opening else None,
            opening_low=opening[1] if opening else None,
            ema9_5m=_round(book.ema9.read()),
            ema21_5m=_round(book.ema21.read()),
        )

    def _technicals(self, v: DailyValues, volume: Volume, intraday: Intraday) -> Technicals:
        r = scoring.read(v, volume.state)
        checks = [
            Check(check="Trend is up", passed=r.trend in ("strong_up", "up")),
            Check(check="Not stretched above MA5", passed=r.bias_pct < scoring.BIAS_LIMIT_PCT),
            Check(
                check="MACD is not turning down",
                passed=r.macd not in ("death_cross", "crossed_below_zero", "bearish"),
            ),
            Check(check="RSI is not overbought", passed=r.rsi != "overbought"),
            Check(
                check="Volume shows no selling pressure",
                passed=None if volume.state is None else volume.state != "heavy_down",
            ),
            Check(
                check="Price is above VWAP",
                passed=None if intraday.vwap is None else v.price >= intraday.vwap,
            ),
        ]
        return Technicals(
            score=r.score,
            signal=r.signal,
            trend=r.trend,
            ma5=round(v.ma5, 2),
            ma10=round(v.ma10, 2),
            ma20=round(v.ma20, 2),
            ma60=round(v.ma60, 2),
            bias_ma5_pct=round(r.bias_pct, 2),
            macd=Macd(
                dif=round(v.dif, 4),
                dea=round(v.dea, 4),
                bar=round((v.dif - v.dea) * 2, 4),
                state=r.macd,
            ),
            rsi=Rsi(
                rsi6=round(v.rsi6, 2),
                rsi12=round(v.rsi12, 2),
                rsi24=round(v.rsi24, 2),
                state=r.rsi,
            ),
            support=[round(x, 2) for x in r.support],
            resistance=[round(x, 2) for x in r.resistance],
            checklist=checks,
            reasons=list(r.reasons),
            risks=list(r.risks),
        )

    def _end_of_minute(self, instrument: str, book: _Book) -> None:
        state, day = book.state, book.day
        values = state.at(day.close, day.high) if state else None
        if not self.watching or state is None or values is None or book.price_time is None:
            return
        symbol, price, at = instrument.partition(":")[2], day.close, book.price_time
        volume = self._volume(book)
        signal = scoring.read(values, volume.state).signal

        def add(kind: EventKind, message: str) -> None:
            self._seq += 1
            self._events.append(
                Event(
                    seq=self._seq,
                    instrument=instrument,
                    time=at,
                    kind=kind,
                    message=message,
                )
            )

        if book.signal is not None and signal != book.signal:
            add(
                "signal_changed",
                f"{symbol} moved from {scoring.SIGNAL_WORDS[book.signal]} to "
                f"{scoring.SIGNAL_WORDS[signal]} at {price:.2f}.",
            )
        book.signal = signal
        above = price >= values.ma20
        if book.above_ma20 is not None and above != book.above_ma20:
            if above:
                add("regained_ma20", f"{symbol} is back above its 20-day average at {price:.2f}.")
            else:
                add("lost_ma20", f"{symbol} fell below its 20-day average at {price:.2f}.")
        book.above_ma20 = above
        if not book.broke_out and price > state.prior_high20:
            book.broke_out = True
            add("breakout", f"{symbol} crossed its 20-day high of {state.prior_high20:.2f}.")
        if not book.surged and volume.ratio is not None and volume.ratio >= self.surge_ratio:
            book.surged = True
            add("volume_surge", f"{symbol} has traded {volume.ratio:.1f} times its usual volume.")


def _patterns(history: Sequence[Bar]) -> list[Pattern]:
    """Candlestick patterns confirmed by the last finished sessions."""
    if len(history) < MIN_BARS:
        return []
    recent = history[-80:]
    frame = pd.DataFrame([bar.model_dump() for bar in recent])
    frame["date"] = [bar.date.isoformat() for bar in recent]
    hits = detect_candlestick_patterns(frame, days=60, min_bars=MIN_BARS)
    return [
        Pattern(
            name=PATTERN_CATALOG[hit["pattern_id"]].names["en"],
            direction=hit["direction"],
            strength=hit["strength"],
            date=hit["confirmed_date"],
        )
        for hit in select_report_patterns(hits)
    ]


def _round(x: float | None) -> float | None:
    return None if x is None else round(x, 2)
