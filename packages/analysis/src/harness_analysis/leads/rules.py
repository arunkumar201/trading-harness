"""The rules that pick the leads of one session.

* ``breakout``: closed over the highest price of the 20 sessions before, on unusual volume.
* ``announcement``: the company announced something, the price rose, and volume was unusual.

A price under the close before that day proves a lead wrong: the whole move is gone by then.
The 20-day high would be too close, as many breakouts end only a few paise over it.

The technical score in ``score.py`` ranks what they find. It describes past prices and is not a
forecast. Figures are floats until they reach the lead, because nothing here is an order.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Sequence
from datetime import date
from typing import cast

import numpy as np
import pandas as pd
from harness.market import FIELDS, Bar, Panel
from harness.money import inr, money
from harness_market.announcements import Announcement

from harness_analysis.daily import DailyState
from harness_analysis.leads.types import MOST, Lead, Picks, Source
from harness_analysis.score import Reading, read, volume_state

RULES = ("breakout", "announcement")
HISTORY = 60  # sessions read, so the list does not depend on how much history is loaded
WINDOW = 20
MIN_TRADED_VALUE = 100_000_000.0  # rupees a day
JUMP = 0.20  # the widest daily price band of NSE
GAP_DOWN = 0.15  # an opening this far down is more often a bonus issue than a real fall


def pick(
    panel: Panel,
    day: date,
    announcements: Sequence[Announcement] = (),
    *,
    only: Collection[str] = RULES,
    min_traded_value: float = MIN_TRADED_VALUE,
    unusual_volume: float = 2.0,
) -> Picks:
    """At most ten leads from the bars up to ``day``, best score first.

    ``only`` names the rules to use, so that one can be tested without the other.
    ``min_traded_value`` is the least average value traded a day, in rupees, and
    ``unusual_volume`` how many times its usual volume a stock must trade. Both averages are over
    the 20 sessions before ``day``, so one busy day does not lift a thin stock over the floor.
    A stock that has no price in one of those sessions is left out.
    """
    upto = pd.Timestamp(day)
    frames = [panel[f].loc[:upto].iloc[-HISTORY:] for f in FIELDS]
    index = cast("pd.DatetimeIndex", frames[0].index)
    if not len(index) or index[-1] != upto:
        return Picks(issues=(f"There are no prices for {day}.",))
    if len(index) <= WINDOW:
        return Picks(issues=(f"The rules need {WINDOW + 1} sessions of prices.",))
    days = index.date
    bars = np.round(np.stack([f.to_numpy(dtype=float) for f in frames]), 2)
    high, close, volume = bars[1], bars[3], bars[4]

    before = slice(-WINDOW - 1, -1)
    usual = volume[before].mean(axis=0)
    value = (close * volume)[before].mean(axis=0)
    level = high[before].max(axis=0)
    traded = (bars[:, -WINDOW - 1 :] > 0).all(axis=(0, 1))  # a missing price is not over zero
    moves, jumped = _jumps(bars)

    since = days[-2]  # what came out after that session's close could only move this one
    news: defaultdict[str, list[Announcement]] = defaultdict(list)
    recent = {item for item in announcements if since <= item.date <= day}
    for item in sorted(recent, key=lambda a: (-a.date.toordinal(), a.model_dump_json())):
        news[item.symbol].append(item)

    found: list[tuple[int, float, str, Lead]] = []
    issues = []
    columns = {str(symbol): i for i, symbol in enumerate(frames[0].columns)}
    for symbol, i in sorted(columns.items()):
        if not traded[i] or value[i] < min_traded_value:
            continue
        if jumped[:, i].any():
            last = int(np.flatnonzero(jumped[:, i])[-1])
            issues.append(
                f"{symbol} is left out: its price moved {moves[last, i]:+.1%} on {days[last + 1]}, "
                "which looks like a split or bonus issue that is not loaded."
            )
            continue
        price, previous, times = close[-1, i], close[-2, i], volume[-1, i] / usual[i]
        broke_out = "breakout" in only and price > level[i]
        said = news[symbol] if "announcement" in only and price > previous else []
        if times < unusual_volume or not (broke_out or said):
            continue
        rules, reasons, against = [], [], []
        if broke_out:
            rules.append("breakout")
            reasons.append(
                f"Closed at {inr(price)}, over {inr(level[i])}, its highest price of the "
                f"{WINDOW} sessions before."
            )
        if said:
            rules.append("announcement")
            reasons.append(
                f"Rose {price / previous - 1:.1%} with a company announcement on {said[0].date}."
            )
            against.append(
                "The rule does not read the announcement. It may be routine, or have come after "
                "trading ended."
            )
        reasons.append(f"Traded {times:.1f} times its usual volume.")
        reading = _read(days, bars[:, :, i])
        against += [
            *reading.risks,
            f"A fall of {1 - previous / price:.1%} would undo the whole rise of that day.",
        ]
        lead = Lead(
            instrument_id=f"NSE:{symbol}",
            rank=1,  # set below
            rules=tuple(rules),
            reasons=(*reasons, *reading.reasons),
            against=tuple(against),
            close=money(price),
            invalid_below=money(previous),
            sources=tuple(Source(title=a.subject, url=a.attachment) for a in said),
        )
        found.append((-reading.score, -times, symbol, lead))
    best = sorted(found, key=lambda f: f[:3])[:MOST]
    return Picks(
        leads=tuple(
            lead.model_copy(update={"rank": rank}) for rank, (*_, lead) in enumerate(best, 1)
        ),
        issues=tuple(issues),
    )


def _jumps(bars: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Each stock's move from its close before, and whether it is too large to be real.

    A split shows at the open, so a small one is found there: 1 bonus share for 5 opens 17% down.
    shortcut: a bonus of 1 for 6 or less is not found. Load the corporate actions for that.
    """
    open_, close = bars[0], bars[3]
    # Compare with the last price there was, in case the stock did not trade in between.
    before = pd.DataFrame(close).ffill().to_numpy()[:-1]
    with np.errstate(divide="ignore", invalid="ignore"):
        moves = close[1:] / before - 1
        opened = open_[1:] / before - 1
    return moves, (np.abs(moves) > JUMP) | (opened < -GAP_DOWN)


def _read(days: np.ndarray, bars: np.ndarray) -> Reading:
    """The technical score after the last of these sessions, as the analysis panel works it out."""
    whole = np.isfinite(bars).all(axis=0)
    history = [
        Bar(date=d, open=o, high=h, low=lo, close=c, volume=int(v))
        for d, (o, h, lo, c, v) in zip(days[whole], bars[:, whole].T.tolist(), strict=True)
    ]
    *finished, last = history
    state = DailyState.prepare(finished)
    values = state.at(last.close, last.high) if state else None
    if state is None or values is None:
        raise ValueError(f"the score needs {WINDOW} sessions")
    change = last.close - state.previous_close
    return read(values, volume_state(last.volume / state.volume5, change))
