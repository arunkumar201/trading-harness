"""Indian delivery-trade charges and slippage.

Rates were read on 2026-12-22 from the Zerodha charges page and its bulletin on BSE charges from
2027-01-01. The shape of the charge stack follows Vibe-Trading (MIT); see THIRD_PARTY_NOTICES.md.
Charges change, so each rate has a start date. Dates before the first row use the first row.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from pydantic import Field

from .types import Record

STT = 0.001  # each side, delivery
STAMP_DUTY = 0.00015  # buy side only
SEBI_FEE = 0.000001  # each side, 10 rupees per crore
GST = 0.18  # on brokerage, exchange and SEBI fees

# (first session, fraction of turnover per side). NSE includes its investor protection fund fee.
# A test compares every row with the sourced table in harness_backtest.charges.
# BSE rates are for the main groups; groups such as X, XT and Z are charged more.
EXCHANGE_FEES: dict[str, tuple[tuple[str, float], ...]] = {
    "NSE": (
        ("1900-01-01", 0.0000335),
        ("2024-04-01", 0.0000332),
        ("2024-10-01", 0.0000307),
    ),
    "BSE": (("1900-01-01", 0.0000375), ("2027-01-01", 0.00003)),
}


class CostSettings(Record):
    """Assumptions about one trade."""

    order_value: float = Field(default=100_000, gt=0, description="INR per stock")
    brokerage_rate: float = Field(default=0.0, ge=0, description="Per side; GST is added")
    depository_charge: float = Field(default=15.34, ge=0, description="INR per sell, with GST")
    half_spread: float = Field(default=0.0005, ge=0, description="Paid on each side")
    impact: float = Field(default=0.5, ge=0, description="Square-root market impact factor")


def round_trip_cost(
    instrument_id: pd.Series,
    session: pd.Series,
    median_turnover: pd.Series,
    daily_volatility: pd.Series,
    settings: CostSettings,
) -> np.ndarray:
    """Buying and selling cost as a fraction of the order value, one number per row."""
    exchange = instrument_id.str.slice(0, 3).to_numpy()
    when = pd.DatetimeIndex(session)
    fee = np.full(len(exchange), np.nan)
    for name, schedule in EXCHANGE_FEES.items():
        starts = pd.DatetimeIndex([row[0] for row in schedule])
        rates = np.array([row[1] for row in schedule])
        at = exchange == name
        fee[at] = rates[starts.searchsorted(when[at], side="right") - 1]
    if np.isnan(fee).any():
        raise ValueError("no charge schedule for one of the exchanges")
    taxed = (settings.brokerage_rate + fee + SEBI_FEE) * (1 + GST)
    charges = 2 * (taxed + STT) + STAMP_DUTY + settings.depository_charge / settings.order_value
    share = settings.order_value / np.maximum(median_turnover.to_numpy(dtype="float64"), 1.0)
    impact = settings.impact * daily_volatility.to_numpy(dtype="float64") * np.sqrt(share)
    return np.asarray(charges + 2 * (settings.half_spread + impact), dtype="float64")
