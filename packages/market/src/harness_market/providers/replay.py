"""Plays back a recorded day, in the order the ticks arrived. Repeatable to the byte."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterable, Sequence
from datetime import datetime
from pathlib import Path

from harness_market.ids import InstrumentId
from harness_market.types import Tick, price


def record(path: Path | str, ticks: Iterable[Tick]) -> None:
    """One JSON object per line."""
    with Path(path).open("a", encoding="utf-8") as out:
        for t in ticks:
            row = {
                "instrument": t.instrument,
                "price": str(t.price),
                "quantity": t.quantity,
                "exchange_ts": t.exchange_ts.isoformat(),
                "received_ts": t.received_ts.isoformat(),
                "source": t.source,
                "seq": t.seq,
                "synthetic": t.synthetic,
                "day_volume": t.day_volume,
            }
            out.write(json.dumps(row) + "\n")


def load(path: Path | str) -> list[Tick]:
    ticks = []
    with Path(path).open(encoding="utf-8") as lines:
        for number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                ticks.append(
                    Tick(
                        instrument=InstrumentId(row["instrument"]),
                        price=price(row["price"]),
                        quantity=int(row["quantity"]),
                        exchange_ts=datetime.fromisoformat(row["exchange_ts"]),
                        received_ts=datetime.fromisoformat(row["received_ts"]),
                        source=str(row["source"]),
                        seq=None if row.get("seq") is None else int(row["seq"]),
                        synthetic=bool(row.get("synthetic", False)),
                        day_volume=None
                        if row.get("day_volume") is None
                        else int(row["day_volume"]),
                    )
                )
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError(f"{path}, line {number}: {error}") from None
    return ticks


class ReplaySource:
    name = "replay"

    def __init__(self, ticks: Sequence[Tick] | Path | str) -> None:
        self.ticks = load(ticks) if isinstance(ticks, (str, Path)) else list(ticks)
        self.synthetic = any(t.synthetic for t in self.ticks)

    async def stream(self, instruments: Sequence[InstrumentId]) -> AsyncIterator[Tick]:
        wanted = set(instruments)
        for n, tick in enumerate(self.ticks):
            if not wanted or tick.instrument in wanted:
                yield tick
            if n % 500 == 0:
                await asyncio.sleep(0)
