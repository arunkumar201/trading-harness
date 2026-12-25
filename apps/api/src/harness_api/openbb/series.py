"""The series that this app knows. To add one, check who owns it and what its terms allow first."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Group = Literal["rates", "commodities", "currency", "inflation", "india"]


@dataclass(frozen=True, slots=True)
class Series:
    id: str
    """Its name at FRED."""
    title: str
    group: Group
    unit: str
    every: Literal["day", "month"]
    owner: str
    """Who made the numbers. FRED passes on many that belong to others."""
    factor: str | None = None
    """What it measures in ``harness_research.mapping``, whose rules link that to stocks."""


_FED = "Board of Governors of the Federal Reserve System"
_EIA = "U.S. Energy Information Administration"
_OECD = "OECD"
SERIES: dict[str, Series] = {
    series.id: series
    for series in (
        Series("FEDFUNDS", "US Fed funds rate", "rates", "%", "month", _FED, "us_rates"),
        Series("DGS2", "US 2-year yield", "rates", "%", "day", _FED, "us_rates"),
        Series("DGS10", "US 10-year yield", "rates", "%", "day", _FED, "us_rates"),
        Series(
            "DCOILBRENTEU", "Brent crude", "commodities", "US$ a barrel", "day", _EIA, "crude_oil"
        ),
        Series("DCOILWTICO", "WTI crude", "commodities", "US$ a barrel", "day", _EIA, "crude_oil"),
        Series("DHHNGSP", "Natural gas, Henry Hub", "commodities", "US$ per MMBtu", "day", _EIA),
        Series("DEXINUS", "Rupees for one US dollar", "currency", "₹", "day", _FED, "usd_inr"),
        Series("DTWEXBGS", "US dollar index, broad", "currency", "index", "day", _FED),
        Series(
            "CPIAUCSL",
            "US consumer prices",
            "inflation",
            "index",
            "month",
            "U.S. Bureau of Labor Statistics",
        ),
        Series("INDCPIALLMINMEI", "India consumer prices", "india", "index", "month", _OECD),
        Series("INDIRLTLT01STM", "India 10-year yield", "india", "%", "month", _OECD),
    )
}

__all__ = ["SERIES", "Group", "Series"]
