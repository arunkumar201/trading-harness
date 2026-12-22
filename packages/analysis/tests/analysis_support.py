from __future__ import annotations

from datetime import date, datetime, timedelta

from harness.calendar import IST
from harness.market import Bar
from harness_analysis import LiveAnalysisEngine, LiveQuote, Quality

NAME = "NSE:DEMO"
LIVE_DAY = date(2026, 12, 21)  # a Monday


def bars(closes: list[float], volume: int = 1_000_000) -> list[Bar]:
    """One bar a day ending on the Friday before ``LIVE_DAY``, each with a narrow range."""
    first = LIVE_DAY - timedelta(days=len(closes) + 2)
    return [
        Bar(
            date=first + timedelta(days=i),
            open=close,
            high=close * 1.005,
            low=close * 0.995,
            close=close,
            volume=volume,
        )
        for i, close in enumerate(closes)
    ]


def rising(n: int = 80, start: float = 100.0, step: float = 0.5) -> list[float]:
    return [start + step * i for i in range(n)]


def at(clock: str, on: date = LIVE_DAY) -> datetime:
    return datetime.fromisoformat(f"{on}T{clock}").replace(tzinfo=IST)


def quote(
    clock: str,
    last: float,
    *,
    volume: int = 0,
    seq: int = 1,
    on: date = LIVE_DAY,
    name: str = NAME,
    quality: Quality = Quality.OK,
) -> LiveQuote:
    return LiveQuote(name, last, at(clock, on), seq, volume, quality)


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def engine(closes: list[float] | None = None, **load: object) -> tuple[LiveAnalysisEngine, Clock]:
    clock = Clock()
    made = LiveAnalysisEngine(clock=clock)
    made.load(NAME, bars(closes or rising()), **load)  # type: ignore[arg-type]
    return made, clock
