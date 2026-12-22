"""What a delivery (CNC) trade on NSE or BSE costs, by the date it happened.

Rates change, so each row says from which day it applies. A backtest of 2023 pays 2023's rates.

Sources, read on 22 December 2026:

* Current rates: https://zerodha.com/charges/
* NSE exchange charge before October 2024: https://upstox.com/announcements/updates/nse-transaction-charges-and-stt-from-1st-april-2023/
  and https://onetradejournal.com/brokers/charges-changelog
* Stamp duty from July 2020: https://zerodha.com/z-connect/general/uniform-stamp-duty

Not checked: the DP charge and the BSE rate before their rows below, and how brokers round a day's
STT and stamp duty to whole rupees on the contract note. Each item here is rounded to the paisa.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

Side = Literal["BUY", "SELL"]
Exchange = Literal["NSE", "BSE"]

PAISE = Decimal("0.01")
ZERO = Decimal("0.00")


@dataclass(frozen=True, slots=True)
class Rates:
    """Fractions of the traded value, except ``dp_per_sell``, which is rupees with GST."""

    valid_from: date
    exchange: Decimal  # includes the investor protection fund levy where it is charged apart
    stt_buy: Decimal = Decimal("0.001")
    stt_sell: Decimal = Decimal("0.001")
    sebi: Decimal = Decimal("0.000001")
    stamp_buy: Decimal = Decimal("0.00015")
    gst: Decimal = Decimal("0.18")
    dp_per_sell: Decimal = Decimal("15.34")


@dataclass(frozen=True, slots=True)
class Charges:
    brokerage: Decimal = ZERO
    stt: Decimal = ZERO
    exchange: Decimal = ZERO
    sebi: Decimal = ZERO
    gst: Decimal = ZERO
    stamp_duty: Decimal = ZERO
    dp: Decimal = ZERO

    @property
    def total(self) -> Decimal:
        return sum((getattr(self, f.name) for f in fields(self)), ZERO)

    def __add__(self, other: Charges) -> Charges:
        return Charges(
            **{f.name: getattr(self, f.name) + getattr(other, f.name) for f in fields(self)}
        )


# Oldest first.
SCHEDULES: dict[Exchange, tuple[Rates, ...]] = {
    "NSE": (
        Rates(date(2023, 4, 1), exchange=Decimal("0.0000325")),
        Rates(date(2024, 4, 1), exchange=Decimal("0.0000322")),
        Rates(date(2024, 10, 1), exchange=Decimal("0.0000307")),  # 297 + 10 per crore
    ),
    "BSE": (Rates(date(2024, 10, 1), exchange=Decimal("0.0000375")),),
}


class NoRates(LookupError):
    """There is no charge row for that day."""


def rates_on(day: date, exchange: Exchange = "NSE") -> Rates:
    for rates in reversed(SCHEDULES[exchange]):
        if rates.valid_from <= day:
            return rates
    raise NoRates(
        f"No {exchange} charge rates for {day}. The table starts on "
        f"{SCHEDULES[exchange][0].valid_from}."
    )


def earliest_day(exchange: Exchange = "NSE") -> date:
    return SCHEDULES[exchange][0].valid_from


def charges_for(
    day: date,
    side: Side,
    value: Decimal,
    *,
    exchange: Exchange = "NSE",
    brokerage_rate: Decimal = ZERO,
    brokerage_cap: Decimal | None = None,
    dp: bool = True,
    rates: Rates | None = None,
) -> Charges:
    """Charges on one delivery order worth ``value`` rupees.

    The DP charge is taken once per stock per day when selling. Pass ``dp=False`` for a second sale
    of the same stock on the same day.
    """
    if value < 0:
        raise ValueError("value can't be negative")
    if value == 0:
        return Charges()
    r = rates or rates_on(day, exchange)
    brokerage = value * brokerage_rate
    if brokerage_cap is not None:
        brokerage = min(brokerage, brokerage_cap)
    brokerage, on_exchange, sebi = map(_paise, (brokerage, value * r.exchange, value * r.sebi))
    buying = side == "BUY"
    return Charges(
        brokerage=brokerage,
        stt=_paise(value * (r.stt_buy if buying else r.stt_sell)),
        exchange=on_exchange,
        sebi=sebi,
        gst=_paise((brokerage + on_exchange + sebi) * r.gst),
        stamp_duty=_paise(value * r.stamp_buy) if buying else ZERO,
        dp=r.dp_per_sell if dp and not buying else ZERO,
    )


def _paise(value: Decimal) -> Decimal:
    return value.quantize(PAISE, rounding=ROUND_HALF_UP)
