"""How past leads did, against the average stock over the same days.

Results are worked out from the prices each time and not stored, so a corrected price corrects the
record too. They follow the rules of the forecast record (``harness_prediction.labels``): bought at
the next open, sold at the close ``horizon`` sessions after the day of the list. The provider's
panel already has splits and bonuses applied.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd
from harness.calendar import IST, SessionCalendar, open_of, sample_calendar
from harness.charges import broker_charges
from harness.market import MarketDataProvider, UnknownSymbol
from harness_analysis.leads import Lead, shares

from harness_api import schemas
from harness_api.leads import SavedDay

NEEDED = 100
"""With fewer finished leads the record is too short to judge the rules by."""
HORIZONS = (5, 20)
ORDER = Decimal(100_000)
"""Rupees in each stock. It only matters for the depository charge, a fixed sum for each sale."""
_LOCK_MOVE = 0.019
"""A one-price day that moved this much is a circuit limit, as ``harness_prediction.labels`` has it:
nobody could buy on the way up or sell on the way down."""


def record(
    days: Sequence[SavedDay],
    provider: MarketDataProvider,
    *,
    now: datetime,
    limit: int,
    offset: int,
) -> schemas.LeadRecordView:
    """Newest first. Blocks: call it in a thread."""
    names = {i.symbol: i.name for i in provider.instruments()}
    leads = [(saved.list.day, lead) for saved in reversed(days) for lead in saved.list.leads]
    market = _read(provider, leads) if leads else None
    rows = [
        schemas.LeadRecordRow(
            day=day,
            instrument_id=lead.instrument_id,
            symbol=(symbol := lead.instrument_id.partition(":")[2]),
            name=names.get(symbol, ""),
            rank=lead.rank,
            rules=list(lead.rules),
            close=lead.close,
            invalid_below=lead.invalid_below,
            broken=_broken(market, day, lead),
            results=[_result(market, day, lead, horizon) for horizon in HORIZONS],
        )
        for day, lead in leads
        if market is not None
    ]
    return schemas.LeadRecordView(
        synthetic=provider.synthetic,
        needed=NEEDED,
        totals=[
            _total(horizon, [row.results[place] for row in rows])
            for place, horizon in enumerate(HORIZONS)
        ],
        rows=rows[offset : offset + limit],
        count=len(rows),
        evenings=_evenings(
            {saved.list.day for saved in days},
            sample_calendar() if provider.synthetic else SessionCalendar(),
            now,
        ),
    )


def _evenings(saved: set[date], calendar: SessionCalendar, now: datetime) -> schemas.LeadEvenings:
    """A list can be saved until the next session opens, so only then is its evening missed."""
    today = now.astimezone(IST).date()
    day = min(saved, default=today)
    opened = []
    while day <= today and calendar.covers(day.year):
        if calendar.is_session(day) and open_of(day) <= now:
            opened.append(day)
        day += timedelta(days=1)
    missing = [d for d in reversed(opened[:-1]) if d not in saved]
    return schemas.LeadEvenings(
        saved=len(saved), expected=len(saved) + len(missing), missing=missing
    )


@dataclass(frozen=True, slots=True)
class _Market:
    """Sessions down, stocks across."""

    days: pd.DatetimeIndex
    symbols: pd.Index[str]
    open: np.ndarray
    low: np.ndarray
    close: np.ndarray
    newest_close: np.ndarray
    """``close``, or the one before it on a day without trade."""
    can_buy: np.ndarray
    can_sell: np.ndarray
    returns: dict[tuple[int, int], np.ndarray] = field(default_factory=dict)
    """By first and last session, as the leads of one day share theirs."""

    def first_session(self, day: date) -> int:
        """The row of the session after ``day``."""
        return int(self.days.searchsorted(pd.Timestamp(day), side="right"))

    def column(self, lead: Lead) -> int | None:
        found = int(self.symbols.get_indexer(pd.Index([_symbol(lead)]))[0])
        return None if found < 0 else found


def _symbol(lead: Lead) -> str:
    """As the provider spells it: ``RELIANCE``, but ``BSE:RELIANCE``."""
    return lead.instrument_id.removeprefix("NSE:")


def _read(provider: MarketDataProvider, leads: Sequence[tuple[date, Lead]]) -> _Market:
    symbols = set(shares(provider, gone=True))
    for symbol in {_symbol(lead) for _, lead in leads} - symbols:
        if _has_prices(provider, symbol):
            symbols.add(symbol)
    panel = provider.panel(sorted(symbols), min(day for day, _ in leads), provider.last_session())
    columns = panel["close"].columns
    # A price of zero is a missing one.
    opened, high, low, close = (
        panel[field][columns].where(lambda prices: prices > 0).to_numpy(dtype=float)
        for field in ("open", "high", "low", "close")
    )
    newest = pd.DataFrame(close).ffill()
    before = newest.shift(1).to_numpy()
    with np.errstate(invalid="ignore"):
        locked = (high == low) & (np.abs(close / before - 1) >= _LOCK_MOVE)
        can_buy = np.isfinite(opened) & np.isfinite(close) & ~(locked & (close > before))
        can_sell = np.isfinite(close) & ~(locked & (close < before))
    return _Market(
        days=pd.DatetimeIndex(panel["close"].index),
        symbols=columns,
        open=opened,
        low=low,
        close=close,
        newest_close=newest.to_numpy(),
        can_buy=can_buy,
        can_sell=can_sell,
    )


def _has_prices(provider: MarketDataProvider, symbol: str) -> bool:
    try:
        provider.raw_closes([symbol])
    except UnknownSymbol:
        return False
    return True


def _result(market: _Market, day: date, lead: Lead, horizon: int) -> schemas.LeadResult:
    first, column = market.first_session(day), market.column(lead)
    due = first + horizon - 1
    if due >= len(market.days):
        return schemas.LeadResult(horizon=horizon, status="open")
    if column is None or not market.can_buy[first, column]:
        return schemas.LeadResult(horizon=horizon, status="no_result")
    # Never sold again (delisted, suspended): it counts at its last price, or losers would vanish.
    sales = np.flatnonzero(market.can_sell[due:, column])
    last = due + int(sales[0]) if len(sales) else due
    returns = _returns(market, first, last)
    return schemas.LeadResult(
        horizon=horizon,
        status="done",
        ended_on=market.days[last].date(),
        return_pct=float(returns[column]),
        average_pct=float(np.nanmean(returns)),
    )


def _returns(market: _Market, first: int, last: int) -> np.ndarray:
    """What each stock returned after charges, in percent of all that was paid."""
    if (first, last) in market.returns:
        return market.returns[first, last]
    bought, sold = market.days[first].date(), market.days[last].date()
    growth = np.where(market.can_buy[first], market.newest_close[last] / market.open[first], np.nan)
    buying = float(broker_charges(bought, "BUY", ORDER).total / ORDER)
    selling = float(broker_charges(sold, "SELL", ORDER, dp=False).total / ORDER)
    depository = float(broker_charges(sold, "SELL", ORDER).dp / ORDER)
    market.returns[first, last] = returns = 100 * (
        (growth * (1 - selling) - depository) / (1 + buying) - 1
    )
    return returns


def _broken(market: _Market, day: date, lead: Lead) -> bool | None:
    """Judged on the low, not the close: a trade under the price at any time proves it wrong.

    From the next session to the longest horizon, or to today. The panel may be restated for a later
    split or dividend, so the price moves by as much as the close it was saved with.
    """
    first, column = market.first_session(day), market.column(lead)
    if column is None or first == 0 or market.days[first - 1].date() != day:
        return None
    lows = market.low[first : first + max(HORIZONS), column]
    limit = float(lead.invalid_below / lead.close) * market.close[first - 1, column]
    if np.isnan(limit) or not np.isfinite(lows).any():
        return None
    return bool(np.nanmin(lows) < limit * (1 - 1e-9))  # a restated price is off by a rounding


def _total(horizon: int, results: Sequence[schemas.LeadResult]) -> schemas.LeadTotal:
    done = [
        (r.return_pct, r.average_pct)
        for r in results
        if r.return_pct is not None and r.average_pct is not None
    ]
    count = len(done)
    return schemas.LeadTotal(
        horizon=horizon,
        finished=count,
        open=sum(r.status == "open" for r in results),
        without_result=sum(r.status == "no_result" for r in results),
        beat_average=sum(own > average for own, average in done),
        mean_return_pct=sum(own for own, _ in done) / count if count else None,
        mean_average_pct=sum(average for _, average in done) / count if count else None,
        enough=count >= NEEDED,
    )
