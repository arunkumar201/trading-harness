"""What a trade in an ordinary share on NYSE or Nasdaq costs, by the date it happened, in dollars.

Three official fees, and what the broker takes. The SEC, FINRA and the audit trail (CAT) bill
brokers, who pass the fees on. A row with a rate of zero is an official pause, not a gap.

* **Rounding.** No official rule says how a broker rounds one customer's fee. Each fee is rounded up
  to the next cent, for each trade, which many brokers do. Some round to the nearest cent, or add up
  a day first. So a total can be a few cents above that of a real broker.
* **Dates.** All rates go by the trade date, as FINRA has it. For a trade on an exchange the SEC's
  own fee goes by the settlement date, so on the last session or two before a change a real bill can
  have the newer rate.
* **Left out.** FINRA also recovers its own audit trail costs from brokers. No source shows that
  customers pay that. FINRA's fee is not due on a price below its rate, which is less than a cent.

The table ends with 2026, because one audit trail fee for January 2027 is announced but not filed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, Decimal

from harness.domain.charges import Side, Source
from harness.domain.money import Money, Price, Quantity

_CENT = Decimal("0.01")
_NONE = Decimal(0)


@dataclass(frozen=True, slots=True)
class Fee:
    valid_from: date
    rate: Decimal
    source: Source
    most: Decimal | None = None
    """The most that one trade pays."""


def _row(valid_from: date, rate: str, url: str, most: str | None = None) -> Fee:
    source = Source(url, checked_on=date(2026, 12, 25))
    return Fee(valid_from, Decimal(rate), source, None if most is None else Decimal(most))


_FINRA = "https://www.finra.org/sites/default/files"
_FINRA_2020 = f"{_FINRA}/2020-10/SR-FINRA-2020-032.pdf"
_CAT = "https://www.catnmsplan.com/sites/default/files"
_CAT_FIRST = f"{_CAT}/2024-08/08.01.24-CAT-Fee-Alert_2024-1.pdf"  # nothing was due before it
_CAT_STOP = f"{_CAT}/2025-11/11.25.25-CAT-Fee-Alert-2025-4.pdf"
_SEC_RULES = "https://www.sec.gov/files/rules/sro/finra/2026"

# In every table the oldest row is first, and a row holds until the next one starts.

SEC_FEE = (
    _row(date(2023, 2, 27), "0.000008", f"{_FINRA}/2023-02/Information-Notice-022723.pdf"),
    _row(date(2024, 5, 22), "0.0000278", f"{_FINRA}/2024-05/Information-Notice-050124.pdf"),
    _row(date(2025, 5, 14), "0", f"{_FINRA}/2025-04/Information-Notice-20250424.pdf"),
    _row(
        date(2026, 4, 4),
        "0.0000206",
        "https://www.finra.org/rules-guidance/notices/information-notice-20260317",
    ),
)
"""Section 31 fee: a fraction of the value sold."""

TAF = (
    _row(date(2023, 1, 1), "0.000145", _FINRA_2020, most="7.27"),
    _row(date(2024, 1, 1), "0.000166", _FINRA_2020, most="8.30"),
    _row(date(2026, 1, 1), "0.000195", f"{_FINRA}/2024-11/sr-finra-2024-019.pdf", most="9.79"),
    _row(date(2026, 10, 1), "0", f"{_SEC_RULES}/34-106409-ex5.pdf", most="0"),
)
"""FINRA's trading activity fee: dollars for each share sold."""

CAT_FEE = (
    _row(date(2023, 4, 1), "0", _CAT_FIRST),
    _row(date(2024, 9, 1), "0.000035", _CAT_FIRST),
    _row(date(2025, 1, 1), "0.000022", f"{_CAT}/2025-01/01.28.25-CAT_Fee_Alert_2025-1.pdf"),
    _row(date(2025, 7, 1), "0.000009", f"{_CAT}/2025-08/08.14.25-CAT-Fee-Alert-2025-3.pdf"),
    _row(date(2025, 12, 1), "0", _CAT_STOP),
    _row(date(2026, 5, 1), "0.000001", f"{_SEC_RULES}/34-105449.pdf"),
)
"""The running cost of the audit trail: dollars for each share, bought or sold."""

CAT_PAST = (
    _row(date(2023, 4, 1), "0", _CAT_FIRST),
    _row(date(2024, 10, 1), "0.000013", f"{_CAT}/2024-08/08.08.24-CAT-Fee-Alert_2024-2.pdf"),
    _row(date(2025, 12, 1), "0", _CAT_STOP),
    _row(date(2026, 5, 1), "0.000002", f"{_SEC_RULES}/34-105470.pdf"),
)
"""Its past costs, on the same shares. One bill has both, so they are added before rounding."""

FEES = (SEC_FEE, TAF, CAT_FEE, CAT_PAST)
FIRST_DAY = max(rows[0].valid_from for rows in FEES)
LAST_DAY = date(2026, 12, 31)


def us_charges(
    day: date, side: Side, quantity: Quantity, price: Price, broker_fee: Money
) -> dict[str, Money] | None:
    """The items of one trade, or None on a day the table doesn't cover."""
    if not FIRST_DAY <= day <= LAST_DAY:
        return None
    sold = int(quantity) if side == "SELL" else 0
    sec, taf = _on(SEC_FEE, day), _on(TAF, day)
    activity = sold * taf.rate
    return {
        "broker_fee": broker_fee,
        "sec_fee": _cents_up(sold * price * sec.rate),
        "taf": _cents_up(activity if taf.most is None else min(activity, taf.most)),
        "cat_fee": _cents_up(quantity * (_on(CAT_FEE, day).rate + _on(CAT_PAST, day).rate)),
    }


def _on(rows: tuple[Fee, ...], day: date) -> Fee:
    return next(row for row in reversed(rows) if row.valid_from <= day)


def _cents_up(amount: Decimal) -> Money:
    return Money(amount.quantize(_CENT, rounding=ROUND_CEILING), "USD")
