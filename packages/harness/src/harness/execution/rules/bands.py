"""Price bands (circuit limits), stock by stock and by date.

NSE and BSE set a band per stock (2, 5, 10 or 20 percent) and none for stocks with derivatives, and
change them over time. Load the exchange's list into :class:`PriceBands`. A stock with no row gets
``default``, and the report says how many were assumed.
"""

from __future__ import annotations

import csv
from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from pathlib import Path
from typing import Any

from harness.domain import Side
from harness.execution.rules.reasons import BlockReason
from harness.money import to_tick

TICK = Decimal("0.05")
DEFAULT_BAND = Decimal("0.20")


def band_limits(previous_close: Decimal, band: Decimal, tick: Decimal) -> tuple[Decimal, Decimal]:
    """(lowest, highest) price allowed that day, each rounded to the tick inside the band."""
    return (
        to_tick(previous_close * (1 - band), tick, ROUND_CEILING),
        to_tick(previous_close * (1 + band), tick, ROUND_FLOOR),
    )


def band_block(side: Side, price: Decimal, low: Decimal, high: Decimal) -> BlockReason | None:
    """Why ``side`` has nobody to trade with at ``price``: at the top only buyers are left, at the
    bottom only sellers."""
    if side == "BUY":
        return BlockReason.UPPER_BAND if price >= high else None
    return BlockReason.LOWER_BAND if price <= low else None


@dataclass(frozen=True, slots=True)
class BandRow:
    symbol: str
    valid_from: date
    band: Decimal | None  # a fraction; None means the stock has no fixed band


class PriceBands:
    def __init__(self, rows: Iterable[BandRow] = (), default: Decimal | None = DEFAULT_BAND):
        self.default = default
        self._rows: dict[str, list[BandRow]] = {}
        for row in sorted(rows, key=lambda r: (r.symbol, r.valid_from)):
            self._rows.setdefault(row.symbol, []).append(row)

    @classmethod
    def from_csv(cls, path: Path | str, default: Decimal | None = DEFAULT_BAND) -> PriceBands:
        """Columns ``symbol,valid_from,band_pct``. An empty ``band_pct`` means no band."""
        with open(path, newline="", encoding="utf-8") as handle:
            rows = [
                BandRow(
                    symbol=r["symbol"].strip().upper(),
                    valid_from=date.fromisoformat(r["valid_from"]),
                    band=Decimal(r["band_pct"]) / 100 if r["band_pct"].strip() else None,
                )
                for r in csv.DictReader(handle)
            ]
        return cls(rows, default)

    def to_state(self) -> dict[str, Any]:
        """Plain JSON values, with every band as text."""

        def text(band: Decimal | None) -> str | None:
            return None if band is None else str(band)

        rows = [row for rows in self._rows.values() for row in rows]
        return {
            "default": text(self.default),
            "rows": [[r.symbol, r.valid_from.isoformat(), text(r.band)] for r in rows],
        }

    def _row(self, symbol: str, day: date) -> BandRow | None:
        rows = self._rows.get(symbol, [])
        at = bisect_right(rows, day, key=lambda r: r.valid_from)
        return rows[at - 1] if at else None

    def known(self, symbol: str, day: date) -> bool:
        return self._row(symbol, day) is not None

    def band(self, symbol: str, day: date) -> Decimal | None:
        row = self._row(symbol, day)
        return self.default if row is None else row.band

    def limits(self, symbol: str, day: date, previous_close: Decimal) -> tuple[Decimal, Decimal]:
        """(lowest, highest) price allowed that day. Raises if the stock has no band."""
        band = self.band(symbol, day)
        if band is None:
            raise ValueError(f"{symbol} has no price band on {day}")
        return band_limits(previous_close, band, TICK)

    def block(
        self, symbol: str, day: date, side: Side, price: Decimal, previous_close: Decimal
    ) -> BlockReason | None:
        """Why ``side`` can't trade at ``price`` that day, or None if the band doesn't stop it."""
        if self.band(symbol, day) is None:
            return None
        return band_block(side, price, *self.limits(symbol, day, previous_close))

    def locked(
        self, symbol: str, day: date, side: Side, price: Decimal, previous_close: Decimal
    ) -> bool:
        """True if ``price`` sits on the limit where this side has nobody to trade with."""
        return self.block(symbol, day, side, price, previous_close) is not None
