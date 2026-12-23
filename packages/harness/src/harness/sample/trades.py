"""Turns daily bars into the trades that could have made them."""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import pairwise

from harness.domain import Bar, InstrumentId, Price, Quality, Quantity, Quote

PROVIDER = "sample"
SEED = 7
SESSION = timedelta(hours=6, minutes=15)
TICK = Decimal("0.05")
PACES = (8, 10, 12, 15, 20)
"""Usual seconds between two trades of a stock. Busy and quiet stocks take turns."""


@dataclass(frozen=True, slots=True)
class Trade:
    quote: Quote
    """``sequence`` counts one stock's trades in the order they happened."""
    quantity: Quantity


def make_trades(bars: Sequence[Bar], seed: int = SEED) -> list[Trade]:
    """In the order received. Each stock's trades have its bar's open, high, low, close and volume.

    Only ``Random.random`` is used, whose numbers Python keeps the same between versions.
    """
    out = [
        trade
        for bar in bars
        for trade in _one_stock(bar, random.Random(f"{seed}:{bar.instrument_id}:{bar.start}"))  # noqa: S311 - made-up prices
    ]
    return sorted(out, key=received)


def received(trade: Trade) -> tuple[datetime, InstrumentId, int]:
    quote = trade.quote
    return quote.received_ts, quote.instrument_id, quote.sequence


def _one_stock(bar: Bar, rng: random.Random) -> list[Trade]:
    pace = PACES[int(rng.random() * len(PACES))]
    times, at = [], 0.0
    while at < SESSION.total_seconds() - 1:
        times.append(bar.start + timedelta(milliseconds=int(at * 1000)))
        at += pace * (0.5 + rng.random())  # never a long pause: a normal day has no gaps
    prices = _path(bar, len(times), rng)
    sizes = [0.2 + rng.random() for _ in times]
    shares = [int(bar.volume * size / sum(sizes)) for size in sizes]
    shares[-1] += bar.volume - sum(shares)
    return [
        Trade(
            Quote(
                instrument_id=bar.instrument_id,
                last=price,
                exchange_ts=when,
                received_ts=when + timedelta(milliseconds=50 + int(rng.random() * 200)),
                sequence=number,
                provider=PROVIDER,
                quality=Quality.SIMULATED,
            ),
            Quantity(count),
        )
        for number, (when, price, count) in enumerate(zip(times, prices, shares, strict=True), 1)
    ]


def _path(bar: Bar, count: int, rng: random.Random) -> list[Price]:
    """From the open to the close by way of the high and the low, in whole ticks."""
    first, high, low, last = (int(p / TICK) for p in (bar.open, bar.high, bar.low, bar.close))
    early = int(count * (0.2 + 0.2 * rng.random()))
    late = int(count * (0.6 + 0.2 * rng.random()))
    turns = (high, low) if rng.random() < 0.5 else (low, high)
    points = [(0, first), (early, turns[0]), (late, turns[1]), (count - 1, last)]
    out = []
    for (start, begin), (end, finish) in pairwise(points):
        for step in range(start, end):
            level = begin + (finish - begin) * (step - start) // (end - start)
            wobble = 0 if step == start else int(rng.random() * 5) - 2
            out.append(min(high, max(low, level + wobble)))
    return [Price(ticks * TICK) for ticks in [*out, last]]
