from __future__ import annotations

from datetime import date, datetime, timedelta

from harness_market import InstrumentId, Tick, TimeBar
from harness_market.session import IST
from harness_market.types import price

DAY = date(2026, 12, 21)  # a Monday session
INFY = InstrumentId("NSE:INFY")
TCS = InstrumentId("NSE:TCS")


def at(clock: str, day: date = DAY) -> datetime:
    return datetime.combine(day, datetime.strptime(clock, "%H:%M:%S").time(), IST)


def tick(
    clock: str,
    value: float,
    quantity: int = 10,
    *,
    instrument: InstrumentId = INFY,
    seq: int | None = None,
    day: date = DAY,
    delay: float = 0.1,
) -> Tick:
    exchange = at(clock, day)
    return Tick(
        instrument=instrument,
        price=price(value),
        quantity=quantity,
        exchange_ts=exchange,
        received_ts=exchange + timedelta(seconds=delay),
        source="test",
        seq=seq,
    )


def values(b: TimeBar) -> str:
    prices = " ".join(f"{p.normalize():f}" for p in (b.open, b.high, b.low, b.close))
    return f"{prices} v{b.volume} r{b.revision} {','.join(sorted(b.flags))}"


def line(kind: str, b: TimeBar, previous: TimeBar | None = None) -> str:
    """One bar in the expected-bar files."""
    was = "" if previous is None else f" was {values(previous)}"
    return f"{kind:10} {b.interval} {b.instrument} {b.start:%H:%M} {values(b)}{was}\n"
