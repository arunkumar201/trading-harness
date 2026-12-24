"""What a delivery (CNC) trade on NSE or BSE costs, by the date it happened.

Rates change, so each row says from which day it applies. A backtest of 2023 pays 2023's rates.

Every rate has its source beside it (:data:`SOURCES`, ``Rates.exchange_source``). A source marked
``confirmed=False`` is not from an exchange, SEBI or government document, or was not checked.

Gaps: NSE before April 2023 is left out, as its charge then depended on the stock's index and on the
broker's monthly turnover. From April 2023 to September 2024 NSE still charged by monthly turnover;
the rows use the first slab. The BSE rates are for groups A and B and other non-exclusive scrips.
How a contract note rounds is not checked: each item here is rounded to the paisa.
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
# A Decimal built from a float, such as Decimal(0.1), has far more digits than any price or rate. So
# has what it is multiplied into, where a large value leaves few of them behind the point.
MAX_DIGITS = 20


@dataclass(frozen=True, slots=True)
class Source:
    url: str
    confirmed: bool = True
    checked_on: date = date(2026, 12, 22)


_NSE_LEVIES = Source(
    "https://www.nseindia.com/static/invest/first-time-investor-sebi-turnover-fees-stt-other-levies"
)
_STT = Source("https://nsearchives.nseindia.com/content/circulars/FATAX73524.pdf")
# The rates that are the same on both exchanges.
SOURCES: dict[str, Source] = {
    "stt_buy": _STT,
    "stt_sell": _STT,
    "sebi": _NSE_LEVIES,
    "stamp_buy": _NSE_LEVIES,  # in force from 1 July 2020
    "gst": _NSE_LEVIES,
    # One broker's charge. CDSL's own part of it is at https://www.cdslindia.com/DP/CurrentDPs.html
    "dp_per_sell": Source("https://zerodha.com/charges/", confirmed=False),
    # Where and how to round. To check against a real contract note.
    "rounding": Source("https://zerodha.com/charges/", confirmed=False),
}


def _nse(circular: int) -> Source:
    return Source(f"https://nsearchives.nseindia.com/content/circulars/FA{circular}.pdf")


def _bse(notice: str) -> Source:
    return Source(
        f"https://www.bseindia.com/markets/MarketInfo/DispNewNoticesCirculars.aspx?page={notice}"
    )


def _exact(name: str, value: object) -> None:
    if not isinstance(value, Decimal):
        raise TypeError(f"{name} must be a Decimal, not {type(value).__name__}")
    _, digits, exponent = value.as_tuple()
    if not isinstance(exponent, int) or max(len(digits), -exponent) > MAX_DIGITS:
        raise ValueError(f"{name} must be a finite Decimal that was not made from a float")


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
    exchange_source: Source | None = None  # every row of SCHEDULES has one

    def __post_init__(self) -> None:
        for f in fields(self):
            if f.name not in ("valid_from", "exchange_source"):
                _exact(f.name, getattr(self, f.name))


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


def _row(valid_from: date, exchange: str, source: Source) -> Rates:
    return Rates(valid_from, exchange=Decimal(exchange), exchange_source=source)


# Oldest first. A row holds until the next one starts.
SCHEDULES: dict[Exchange, tuple[Rates, ...]] = {
    "NSE": (
        _row(date(2023, 4, 1), "0.0000335", _nse(56129)),  # 325 + 10 per crore to the IPFT
        _row(date(2024, 4, 1), "0.0000332", _nse(61137)),  # 322 + 10
        # 297 + 10. From March 2026 it is split 306.99 + 0.01, the same total (FA73061).
        _row(date(2024, 10, 1), "0.0000307", _nse(64232)),
    ),
    "BSE": (
        _row(date(2022, 12, 1), "0.0000375", _bse("20221109-7")),
        _row(
            date(2027, 1, 1),
            "0.00003",
            Source(
                "https://www.bseindia.com/downloads/UploadDocs/Notices/20261217-21/20261217-21.pdf"
            ),
        ),
    ),
}


# On a delivery trade, as in ``oq_backtest.costs``. The discount brokers charge none.
BROKERAGE: dict[str, Decimal] = {
    "zerodha": ZERO,
    "upstox": ZERO,
    "fyers": ZERO,
    "dhan": ZERO,
    "full_service": Decimal("0.005"),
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
    rounded: bool = True,
) -> Charges:
    """Charges on one delivery order worth ``value`` rupees.

    The DP charge is taken once per stock per day when selling. Pass ``dp=False`` for a second sale
    of the same stock on the same day. ``rounded=False`` gives the amounts before rounding.
    Money and rates must be ``Decimal``.
    """
    _exact("value", value)
    _exact("brokerage_rate", brokerage_rate)
    if brokerage_cap is not None:
        _exact("brokerage_cap", brokerage_cap)
    if value < 0:
        raise ValueError("value can't be negative")
    if value == 0:
        return Charges()
    r = rates or rates_on(day, exchange)
    brokerage = value * brokerage_rate
    if brokerage_cap is not None:
        brokerage = min(brokerage, brokerage_cap)
    to_step = _paise if rounded else (lambda amount: amount)
    brokerage, on_exchange, sebi = map(to_step, (brokerage, value * r.exchange, value * r.sebi))
    buying = side == "BUY"
    return Charges(
        brokerage=brokerage,
        stt=to_step(value * (r.stt_buy if buying else r.stt_sell)),
        exchange=on_exchange,
        sebi=sebi,
        gst=to_step((brokerage + on_exchange + sebi) * r.gst),
        stamp_duty=to_step(value * r.stamp_buy) if buying else ZERO,
        dp=r.dp_per_sell if dp and not buying else ZERO,
    )


def broker_charges(
    day: date, side: Side, value: Decimal, costs: str = "zerodha", *, dp: bool = True
) -> Charges:
    """NSE charges of ``day`` plus the brokerage of the broker named by ``costs``.

    ``zero`` charges nothing at all. A day before the table starts pays its first row.
    """
    if costs == "zero":
        return Charges()
    return charges_for(
        max(day, earliest_day()), side, value, brokerage_rate=BROKERAGE[costs], dp=dp
    )


def _paise(value: Decimal) -> Decimal:
    return value.quantize(PAISE, rounding=ROUND_HALF_UP)
