"""The recorded day: one session of made-up trades with faults planted on purpose."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Literal

from harness.calendar import IST
from harness.domain import InstrumentId, Price, Quality, Quantity, Quote
from harness.sample.market import SampleMarket
from harness.sample.trades import SEED, TICK, Trade, received

DAY = date(2026, 12, 21)
_FOLDER = Path(__file__).parent / "recorded_day"
RECORDED_DAY = _FOLDER / "ticks.jsonl"
RECORDED_FAULTS = _FOLDER / "faults.txt"

FaultKind = Literal["gap", "feed_gap", "duplicate", "late", "price_spike", "future_time"]


@dataclass(frozen=True, slots=True)
class Fault:
    kind: FaultKind
    instrument_id: InstrumentId | None
    """None when every stock is hit."""
    start: datetime
    """The exchange time of the trade, or when a gap begins."""
    end: datetime
    """When a gap ends. The same as ``start`` for one trade."""
    sequence: int | None
    """The trade it was planted on. None for a gap."""
    detail: str


def recorded_day(*, faults: bool = True) -> tuple[list[Trade], list[Fault]]:
    """What ``RECORDED_DAY`` holds, made again. ``faults=False`` gives the same day undamaged."""
    market = SampleMarket(SEED, DAY)
    # One stock of each sector.
    first = {i.sector: InstrumentId.of(i.symbol) for i in reversed(market.instruments())}
    names = sorted(first.values())
    trades = market.trades(names, DAY)
    if not faults:
        return trades, []
    quiet, twice, slow, spike, ahead = names[:5]
    found = []

    def cut(kind: FaultKind, who: InstrumentId | None, start: datetime, end: datetime) -> None:
        trades[:] = [
            t
            for t in trades
            if who not in (None, t.quote.instrument_id) or not start <= t.quote.exchange_ts < end
        ]
        minutes = int((end - start).total_seconds() // 60)
        found.append(Fault(kind, who, start, end, None, f"nothing for {minutes} minutes"))

    def pick(who: InstrumentId, after: datetime) -> Trade:
        return next(
            t for t in trades if t.quote.instrument_id == who and t.quote.exchange_ts >= after
        )

    def plant(kind: FaultKind, old: Trade, detail: str, **changes: object) -> Trade:
        quote = old.quote
        when = quote.exchange_ts
        found.append(Fault(kind, quote.instrument_id, when, when, quote.sequence, detail))
        return replace(old, quote=quote.model_copy(update=changes))

    cut("gap", quiet, _at(10, 30), _at(10, 40))
    cut("feed_gap", None, _at(11, 20), _at(11, 22))

    old = pick(twice, _at(12, 0))
    again = old.quote.received_ts + timedelta(milliseconds=400)
    trades.append(plant("duplicate", old, "sent again 0.4 seconds later", received_ts=again))

    old = pick(slow, _at(12, 30))
    after = old.quote.received_ts + timedelta(seconds=90)
    trades[trades.index(old)] = plant("late", old, "arrives 90 seconds late", received_ts=after)

    old = pick(spike, _at(13, 30))
    wrong = Price((old.quote.last * 5 / 4 / TICK).to_integral_value() * TICK)
    detail = f"price {wrong.normalize():f} instead of {old.quote.last.normalize():f}"
    trades[trades.index(old)] = plant("price_spike", old, detail, last=wrong)

    old = pick(ahead, _at(14, 0))
    early = old.quote.exchange_ts - timedelta(seconds=4)
    detail = "exchange time is 4 seconds after it arrives"
    trades[trades.index(old)] = plant("future_time", old, detail, received_ts=early)

    return sorted(trades, key=received), found


def to_lines(trades: Iterable[Trade]) -> bytes:
    """JSON lines in the format of ``harness_market.providers.record``, so both can read them."""
    rows = (
        {
            "instrument": t.quote.instrument_id,
            "price": str(t.quote.last),
            "quantity": t.quantity,
            "exchange_ts": t.quote.exchange_ts.isoformat(),
            "received_ts": t.quote.received_ts.isoformat(),
            "source": t.quote.provider,
            "seq": t.quote.sequence,
            "synthetic": True,
        }
        for t in trades
    )
    return "".join(json.dumps(row) + "\n" for row in rows).encode()


def read_trades(path: Path = RECORDED_DAY) -> list[Trade]:
    """The trades in the file's order, which is the order received."""
    trades = []
    with path.open(encoding="utf-8") as lines:
        for number, line in enumerate(lines, 1):
            try:
                row = json.loads(line)
                if row["synthetic"] is not True:
                    raise ValueError("this is not marked as sample data")
                quote = Quote(
                    instrument_id=row["instrument"],
                    last=row["price"],
                    exchange_ts=row["exchange_ts"],
                    received_ts=row["received_ts"],
                    sequence=row["seq"],
                    provider=row["source"],
                    quality=Quality.SIMULATED,
                )
                trades.append(Trade(quote, Quantity(row["quantity"])))
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError(f"{path}, line {number}: {error}") from None
    return trades


def fault_list(faults: Iterable[Fault]) -> bytes:
    lines = [
        f"Made-up trades for {DAY:%d %B %Y}, in the order they arrived. No price is real.",
        "These faults were planted on purpose. Times here are exchange times in IST.",
        "",
    ]
    for f in faults:
        until = "" if f.sequence is not None else f" to {f.end.astimezone(IST):%H:%M:%S}"
        which = "" if f.sequence is None else f" (seq {f.sequence})"
        when = f"{f.start.astimezone(IST):%H:%M:%S}{until}"
        lines.append(f"{when:21} {f.instrument_id or 'every stock':14} {f.kind}: {f.detail}{which}")
    return ("\n".join(lines) + "\n").encode()


def _at(hour: int, minute: int) -> datetime:
    return datetime.combine(DAY, time(hour, minute), IST)
