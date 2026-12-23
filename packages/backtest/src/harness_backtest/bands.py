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
from typing import Any, Literal

Side = Literal["BUY", "SELL"]
TICK = Decimal("0.05")
DEFAULT_BAND = Decimal("0.20")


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
        low = (previous_close * (1 - band) / TICK).to_integral_value(ROUND_CEILING) * TICK
        high = (previous_close * (1 + band) / TICK).to_integral_value(ROUND_FLOOR) * TICK
        return low, high

    def locked(
        self, symbol: str, day: date, side: Side, price: Decimal, previous_close: Decimal
    ) -> bool:
        """True if ``price`` sits on the limit where this side has nobody to trade with."""
        if self.band(symbol, day) is None:
            return False
        low, high = self.limits(symbol, day, previous_close)
        return price >= high if side == "BUY" else price <= low
