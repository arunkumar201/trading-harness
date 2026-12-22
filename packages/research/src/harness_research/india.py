"""Names headlines use for large NSE companies, for price files that carry only the symbol.

A starting list written by hand, not an index membership list: a market data source that sends
company names and sectors makes it less needed. A symbol here does nothing unless the app has
prices for it.
"""

from __future__ import annotations

# symbol: (sector, other names). A blank sector is one the sector keywords don't cover.
NSE_LARGE_CAPS: dict[str, tuple[str, tuple[str, ...]]] = {
    "RELIANCE": ("Energy", ("Reliance Industries", "RIL")),
    "ONGC": ("Energy", ("Oil and Natural Gas Corporation", "Oil and Natural Gas Corp")),
    "IOC": ("Energy", ("Indian Oil Corporation", "Indian Oil Corp", "IndianOil")),
    "BPCL": ("Energy", ("Bharat Petroleum",)),
    "NTPC": ("Energy", ()),
    "POWERGRID": ("Energy", ("Power Grid Corporation", "Power Grid Corp")),
    "COALINDIA": ("Energy", ("Coal India",)),
    "TCS": ("IT", ("Tata Consultancy Services",)),
    "INFY": ("IT", ("Infosys",)),
    "HCLTECH": ("IT", ("HCLTech", "HCL Tech", "HCL Technologies")),
    "WIPRO": ("IT", ("Wipro",)),
    "TECHM": ("IT", ("Tech Mahindra",)),
    "HDFCBANK": ("Banks", ("HDFC Bank",)),
    "ICICIBANK": ("Banks", ("ICICI Bank",)),
    "SBIN": ("Banks", ("State Bank of India", "SBI")),
    "AXISBANK": ("Banks", ("Axis Bank",)),
    "KOTAKBANK": ("Banks", ("Kotak Mahindra Bank", "Kotak Bank")),
    "INDUSINDBK": ("Banks", ("IndusInd Bank",)),
    "SUNPHARMA": ("Pharma", ("Sun Pharma", "Sun Pharmaceutical")),
    "DRREDDY": ("Pharma", ("Dr Reddy's", "Dr. Reddy's")),
    "CIPLA": ("Pharma", ("Cipla",)),
    "DIVISLAB": ("Pharma", ("Divi's Laboratories", "Divi's Labs")),
    "MARUTI": ("Auto", ("Maruti Suzuki", "Maruti")),
    "M&M": ("Auto", ("Mahindra and Mahindra", "Mahindra & Mahindra")),
    "BAJAJ-AUTO": ("Auto", ("Bajaj Auto",)),
    "HEROMOTOCO": ("Auto", ("Hero MotoCorp",)),
    "EICHERMOT": ("Auto", ("Eicher Motors",)),
    "HINDUNILVR": ("FMCG", ("Hindustan Unilever", "HUL")),
    "ITC": ("FMCG", ()),
    "NESTLEIND": ("FMCG", ("Nestle India",)),
    "BRITANNIA": ("FMCG", ("Britannia",)),
    "TATASTEEL": ("Metals", ("Tata Steel",)),
    "JSWSTEEL": ("Metals", ("JSW Steel",)),
    "HINDALCO": ("Metals", ("Hindalco",)),
    "VEDL": ("Metals", ("Vedanta",)),
    "LT": ("Infra", ("Larsen & Toubro", "Larsen and Toubro", "L&T")),
    "ULTRACEMCO": ("Infra", ("UltraTech Cement", "UltraTech")),
    "GRASIM": ("Infra", ("Grasim",)),
    "ADANIPORTS": ("Infra", ("Adani Ports",)),
    "ADANIENT": ("", ("Adani Enterprises",)),
    "BHARTIARTL": ("", ("Bharti Airtel", "Airtel")),
    "BAJFINANCE": ("", ("Bajaj Finance",)),
    "ASIANPAINT": ("", ("Asian Paints",)),
    "TITAN": ("", ("Titan Company",)),
}
