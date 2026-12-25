"""How a lead rule would have done on past prices, after charges, against the average stock.
Slippage, when given, is taken from each side of both.

A lead of session ``t`` is bought at the open of the next session and sold at the close of session
``t + horizon``, as the forecasts in ``harness_prediction`` count it. It is compared with holding
every scanned stock in equal parts over the same days, after the same charges. ``min_traded_value``
leaves out of that average the stocks under it, which the rules could not have picked.

Returns are fractions: 0.05 is 5%. They are research readings, not money in a ledger. Prices must
be adjusted for splits and bonuses, or a split looks like a loss.
"""

from __future__ import annotations

import hashlib
from bisect import bisect_left
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import groupby
from statistics import fmean, stdev
from typing import cast

import numpy as np
import pandas as pd
from harness.charges import SCHEDULES, charges_on, earliest_day, rates_on
from harness.domain import (
    ChargeableTrade,
    ChargeBreakdown,
    DataMeta,
    InstrumentId,
    Price,
    Quantity,
    Side,
)
from harness.market import FIELDS, Panel
from harness.money import exact, money
from harness.ports import ChargeSchedule
from harness_market.announcements import Announcement

from harness_analysis.leads.rules import WINDOW
from harness_analysis.leads.types import PickLeads, Picks

HORIZONS = (5, 20)
ORDER_VALUE = Decimal(100_000)
"""Rupees put in each lead. Only the fixed charge for a sale depends on it."""

# One price all day, at least this far above the last close: nobody was selling.
_LOCKED_MOVE = 0.019


_NOW = SCHEDULES["NSE"][-1]
CHARGES = (
    f"NSE delivery charges as they were on each day, without brokerage: {_NOW.stt_buy:.1%} "
    f"transaction tax on both sides, {_NOW.stamp_buy:.3%} stamp duty on the way in, exchange and "
    f"SEBI fees with {_NOW.gst:.0%} GST, and ₹{_NOW.dp_per_sell} for each stock on the way out."
)
"""What ``DeliveryCharges`` takes, in words."""


class LookAhead(ValueError):
    """The rule answers differently when it can see later prices."""


class NotBought(ValueError):
    """There was nothing to buy at the next open: no trade, or a stock locked at its upper limit."""


class DeliveryCharges:
    """What a delivery trade on NSE costs on its day, at a broker that takes no brokerage."""

    def charges(self, trade: ChargeableTrade, /) -> ChargeBreakdown:
        if trade.instrument_id.exchange != "NSE":
            raise ValueError(f"There are no charge rates here for {trade.instrument_id}.")
        return charges_on(trade)


_DELIVERY = DeliveryCharges()


@dataclass(frozen=True, slots=True)
class LeadReturn:
    bought: date
    sold: date
    before_charges: float
    after_charges: float
    average: float
    """The scanned stocks in equal parts over the same days, after the same charges."""
    stopped: bool
    """It did not trade on the day of the sale, so its last price before that counts."""


@dataclass(frozen=True, slots=True)
class WorstRun:
    """The most lead days in a row that did worse than the average stock."""

    first: date
    last: date
    days: int
    difference: float
    """Lead after charges less the average stock, each day counting the same."""


@dataclass(frozen=True, slots=True)
class HorizonResult:
    """Averages are over leads. They are None when no lead has finished."""

    horizon: int
    leads: int
    lead_days: int
    """Days with a finished lead."""
    open: int
    """Leads whose days have not passed yet."""
    not_bought: int
    stopped: int
    gained: float | None
    """Share of leads that were above zero after charges."""
    beat_average: float | None
    before_charges: float | None
    after_charges: float | None
    average: float | None
    difference: float | None
    """Lead after charges less the average stock."""
    error: float | None
    """Standard error of ``difference`` as if every lead were independent, which they are not."""
    worst_run: WorstRun | None
    by_session: tuple[tuple[float, ...], ...] = ()
    """Each session in order whose days have passed: what each of its leads made over the average
    stock. A session without a lead is empty. The gate draws its range from these."""


@dataclass(frozen=True, slots=True)
class Report:
    meta: DataMeta
    data_version: str
    """A hash of every price and announcement that went in."""
    first: date
    last: date
    days: int
    """Sessions on which the rule was asked."""
    quiet_days: int
    """Sessions without a lead."""
    stocks: int
    results: tuple[HorizonResult, ...]
    slippage: float = 0.0
    """The share of the price lost on each side, taken from the leads and the average alike."""


def lead_return(
    panel: Panel,
    instrument_id: str,
    day: date,
    horizon: int,
    charges: ChargeSchedule = _DELIVERY,
) -> LeadReturn | None:
    """How one lead of session ``day`` did, or None while its days have not passed.

    ``panel`` holds every stock that was scanned, since the average comes from it. Raises
    ``NotBought`` if there was nothing to buy at the next open.
    """
    holding = _holding(panel, _row(panel, day), horizon)
    return None if holding is None else _lead_return(holding, instrument_id, charges)


@dataclass(frozen=True, slots=True)
class _Holding:
    """Every scanned stock over the same days."""

    bought: date
    sold: date
    moves: pd.Series[float]  # NaN if the stock was not scanned or could not be bought
    average: float
    stopped: pd.Series[bool]


def _days(panel: Panel) -> pd.DatetimeIndex:
    return cast("pd.DatetimeIndex", panel["close"].index)


def _row(panel: Panel, day: date) -> int:
    at = int(_days(panel).get_indexer(pd.DatetimeIndex([day]))[0])
    if at < 0:
        raise ValueError(f"There are no prices for {day}.")
    return at


def _holding(panel: Panel, at: int, horizon: int, min_traded_value: float = 0.0) -> _Holding | None:
    if horizon < 1:
        raise ValueError("a lead is held for at least one session")
    days = _days(panel)
    buy, sell = at + 1, at + horizon
    if sell >= len(days):
        return None
    close = panel["close"]
    scanned, opens = close.iloc[at], panel["open"].iloc[buy]
    one_price = panel["high"].iloc[buy] == panel["low"].iloc[buy]
    locked = one_price & (opens >= scanned * (1 + _LOCKED_MOVE))
    last = close.iloc[buy : sell + 1].ffill().iloc[-1]
    moves = (last / opens - 1).where(scanned.notna() & (opens > 0) & ~locked)
    counted = moves
    if min_traded_value:
        # As ``rules.pick`` measures it: over the sessions before this one, none of them missing.
        before = slice(max(at - WINDOW, 0), at)
        value = close.iloc[before].round(2) * panel["volume"].iloc[before]
        counted = moves.where(value.mean(skipna=False) >= min_traded_value)
    return _Holding(
        bought=days[buy].date(),
        sold=days[sell].date(),
        moves=moves,
        average=float(counted.mean()),
        stopped=close.iloc[sell].isna(),
    )


def _lead_return(
    holding: _Holding, instrument_id: str, charges: ChargeSchedule, slippage: float = 0.0
) -> LeadReturn:
    instrument = InstrumentId(instrument_id)
    if instrument.key not in holding.moves.index:
        raise ValueError(f"There are no prices for {instrument}.")
    move = float(holding.moves[instrument.key])
    if np.isnan(move):
        raise NotBought(f"{instrument} could not be bought at the open of {holding.bought}.")

    def cost(day: date, side: Side, value: Decimal) -> Decimal:
        # Charges depend on the value alone, so one share at that price stands for the order.
        trade = ChargeableTrade(
            day=day,
            instrument_id=instrument,
            side=side,
            quantity=Quantity(1),
            price=Price(value),
        )
        return charges.charges(trade).total

    # Bought a little higher and sold a little lower.
    kept = (1 - exact(slippage)) / (1 + exact(slippage))

    def after_charges(gross: float) -> float:
        proceeds = money(ORDER_VALUE * (1 + exact(gross)) * kept)
        paid = cost(holding.bought, "BUY", ORDER_VALUE) + cost(holding.sold, "SELL", proceeds)
        return float((proceeds - paid) / ORDER_VALUE - 1)

    return LeadReturn(
        bought=holding.bought,
        sold=holding.sold,
        before_charges=move,
        after_charges=after_charges(move),
        # Charges grow evenly with the value, so this is the average of what each stock kept.
        average=after_charges(holding.average),
        stopped=bool(holding.stopped[instrument.key]),
    )


def evaluate(
    rule: PickLeads,
    panel: Panel,
    meta: DataMeta,
    announcements: Sequence[Announcement] = (),
    *,
    start: date | None = None,
    end: date | None = None,
    horizons: Sequence[int] = HORIZONS,
    charges: ChargeSchedule = _DELIVERY,
    slippage: float = 0.0,
    min_traded_value: float = 0.0,
) -> Report:
    """Ask ``rule`` for the leads of each session from ``start`` to ``end``, and follow them.

    It is given the announcements up to that session, newest first. With ``DeliveryCharges`` the
    first session is not before the table of rates starts.

    Raises ``LookAhead`` if the rule reads a price after the session it is asked about. A rule that
    keeps prices of its own, from outside ``panel``, is not caught.
    """
    days = _days(panel)
    if len(days) and isinstance(charges, DeliveryCharges):
        rates_on(min(end or date.max, days[-1].date()))  # none on the last day: none on any
        start = max(start or date.min, earliest_day("NSE"))
    rows = [
        i
        for i, day in enumerate(days.date)
        if (start is None or day >= start) and (end is None or day <= end)
    ]
    if not rows:
        raise ValueError("There is no session with prices between those days.")
    news = sorted(announcements, key=lambda a: a.date, reverse=True)
    age = [-a.date.toordinal() for a in news]
    picked = {}
    for i in rows:
        known = news[bisect_left(age, -days[i].toordinal()) :]
        picked[i] = _pick(rule, panel, i, known)
    return Report(
        meta=meta,
        data_version=data_version(panel, announcements),
        first=days[rows[0]].date(),
        last=days[rows[-1]].date(),
        days=len(rows),
        quiet_days=sum(not picks.leads for picks in picked.values()),
        stocks=panel["close"].shape[1],
        results=tuple(
            _follow(panel, picked, horizon, charges, slippage, min_traded_value)
            for horizon in horizons
        ),
        slippage=slippage,
    )


def _pick(rule: PickLeads, panel: Panel, at: int, known: Sequence[Announcement]) -> Picks:
    """The rule's leads, asked once with every price and once with only those up to the day."""
    day = _days(panel)[at].date()
    past = {name: frame.iloc[: at + 1] for name, frame in panel.items()}
    with_future = rule(panel, day, known)
    try:
        picks = rule(past, day, known)
    except Exception as error:
        raise LookAhead(f"The rule fails on {day} without later prices: {error}") from error
    if picks != with_future:
        raise LookAhead(f"The rule picks differently on {day} when it can see later prices.")
    return picks


def _follow(
    panel: Panel,
    picked: dict[int, Picks],
    horizon: int,
    charges: ChargeSchedule,
    slippage: float,
    min_traded_value: float,
) -> HorizonResult:
    by_day: dict[date, list[LeadReturn]] = {}
    by_session: list[tuple[float, ...]] = []
    still_open = not_bought = 0
    for at, picks in picked.items():
        holding = _holding(panel, at, horizon, min_traded_value)
        if holding is None:
            still_open += len(picks.leads)
            continue
        results = []
        for lead in picks.leads:
            try:
                results.append(_lead_return(holding, lead.instrument_id, charges, slippage))
            except NotBought:
                not_bought += 1
        if results:
            by_day[_days(panel)[at].date()] = results
        by_session.append(tuple(r.after_charges - r.average for r in results))
    done = [result for results in by_day.values() for result in results]
    ahead = [r.after_charges - r.average for r in done]
    return HorizonResult(
        horizon=horizon,
        leads=len(done),
        lead_days=len(by_day),
        open=still_open,
        not_bought=not_bought,
        stopped=sum(r.stopped for r in done),
        gained=_mean([r.after_charges > 0 for r in done]),
        beat_average=_mean([a > 0 for a in ahead]),
        before_charges=_mean([r.before_charges for r in done]),
        after_charges=_mean([r.after_charges for r in done]),
        average=_mean([r.average for r in done]),
        difference=_mean(ahead),
        error=stdev(ahead) / len(ahead) ** 0.5 if len(ahead) > 1 else None,
        worst_run=_worst_run(by_day),
        by_session=tuple(by_session),
    )


def _mean(values: Sequence[float]) -> float | None:
    return fmean(values) if values else None


def _worst_run(by_day: dict[date, list[LeadReturn]]) -> WorstRun | None:
    daily = [(day, fmean(r.after_charges - r.average for r in rs)) for day, rs in by_day.items()]
    runs = [
        WorstRun(run[0][0], run[-1][0], len(run), fmean(ahead for _, ahead in run))
        for behind, group in groupby(daily, key=lambda item: item[1] < 0)
        if behind and (run := list(group))
    ]
    return max(runs, key=lambda run: (run.days, -run.difference), default=None)


def data_version(panel: Panel, announcements: Sequence[Announcement] = ()) -> str:
    """A hash of every price and announcement, so that a corrected one gives another version."""
    seen = hashlib.sha256()
    close = panel["close"]
    seen.update(repr([str(d) for d in close.index]).encode())
    seen.update(repr([str(symbol) for symbol in close.columns]).encode())
    for name in FIELDS:
        values = panel[name].to_numpy(dtype="<f8")
        # A gap has one spelling here, whatever bits the source used for it.
        seen.update(np.where(np.isnan(values), np.nan, values).tobytes())
    for announcement in announcements:
        seen.update(announcement.model_dump_json().encode())
    return seen.hexdigest()[:16]


def report_text(report: Report) -> str:
    return "\n".join(_lines(report))


def _lines(report: Report) -> Iterator[str]:
    meta = report.meta
    if meta.synthetic:
        yield "SAMPLE DATA: these prices are made up, so this proves nothing about the rules."
        yield ""
    slipped = f" and {report.slippage:.2%} slippage a side" if report.slippage else ""
    yield f"Lead rules on past prices, after delivery charges{slipped}"
    yield f"Data: {meta.source}, version {report.data_version}, {report.stocks} stocks"
    yield (
        f"Tested: {report.days} sessions from {report.first} to {report.last}, "
        f"{report.quiet_days} of them without a lead"
    )
    for result in report.results:
        yield ""
        yield from _horizon_lines(result)
    yield ""
    yield "Read this with care:"
    for caution in cautions(report):
        yield f"- {caution}"


def cautions(report: Report) -> list[str]:
    """What the figures leave open. Show it wherever they show."""
    return [
        "Companies that left the exchange may be missing, which makes the past look better.",
        "Leads of one day move together, and leads of nearby days share their holding days. So "
        "the real error is larger than the plain one.",
        f"Each lead is ₹{ORDER_VALUE:,} from the open to the close. The gap between buying and "
        "selling prices "
        + (
            f"is counted only as {report.slippage:.2%} a side."
            if report.slippage
            else "is not counted."
        ),
        f"There are no charge rates before {earliest_day('NSE')}, so no earlier day is tested.",
        *report.meta.issues,
    ]


def _horizon_lines(result: HorizonResult) -> Iterator[str]:
    yield f"Sold at the close of session {result.horizon} after the lead"
    left = f"{result.open} still open, {result.not_bought} could not be bought"
    if not result.leads:
        yield f"  no finished leads ({left})"
        return
    yield f"  Finished leads      {result.leads} on {result.lead_days} days ({left})"
    if result.stopped:
        yield f"  Stopped trading     {result.stopped}, counted at the last price before the sale"
    yield f"  Gained              {_share(result.gained)} of leads, after charges"
    yield f"  Beat the average    {_share(result.beat_average)} of leads"
    yield f"  Average lead        {_percent(result.after_charges)} after charges"
    yield f"                      {_percent(result.before_charges)} before charges"
    yield f"  Average stock       {_percent(result.average)}"
    error = "" if result.error is None else f", plain error {result.error:.2%}"
    yield f"  Average difference  {_percent(result.difference)}{error}"
    run = result.worst_run
    if run is None:
        yield "  Worst run           no day behind the average stock"
    else:
        yield (
            f"  Worst run           {run.days} lead days in a row behind the average stock, "
            f"{run.first} to {run.last}, {_percent(run.difference)} a lead"
        )


def _percent(value: float | None) -> str:
    return "none" if value is None else f"{value:+.2%}"


def _share(value: float | None) -> str:
    return "none" if value is None else f"{value:.0%}"
