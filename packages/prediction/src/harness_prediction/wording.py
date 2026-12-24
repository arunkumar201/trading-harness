"""Says in plain words what each feature measures, to show beside a forecast it weighed in.

It is kept out of ``features.py``, whose text is part of every model's fingerprint.
"""

from __future__ import annotations

import re

_WHOLE = {
    "candle_body": "The move from open to close on the last day",
    "candle_range": "The day's high to low range",
    "candle_upper": "How far the price fell back from the day's high",
    "candle_lower": "How far the price came up from the day's low",
    "candle_shift": "Where the last close stands in the day's range",
    "gap": "The gap between the last open and the close before it",
    "ret_1": "The last day's price change",
    "momentum_60_5": "The price change over 60 sessions, without the last 5",
    "momentum_252_21": "The price change over a year, without the last month",
    "range_vol_20": "The usual daily range over 20 sessions",
    "illiquidity_20": "How far the price moves for each rupee traded",
    "turnover_20": "The usual value traded in a day",
    "market_vol_20": "How much the whole market swings from day to day",
    "market_breadth": "How many stocks are in the upper half of their range",
}
_BY_LENGTH = {
    "ret": "The price change over {n} sessions",
    "ma": "The distance from the {n}-session average",
    "vol": "How much the price swung over {n} sessions",
    "rsv": "Where the price stands in its {n}-session range",
    "from_high": "The distance below the {n}-session high",
    "up_share": "The share of rises in the moves of {n} sessions",
    "volume_ratio": "The last volume against the {n}-session average",
    "market_ret": "The whole market's change over {n} sessions",
}


def feature_words(name: str) -> str:
    """What a feature measures. It says nothing about the value that this stock has."""
    if name.startswith("rank_"):
        return f"{feature_words(name.removeprefix('rank_'))}, against other stocks"
    if name in _WHOLE:
        return _WHOLE[name]
    found = re.fullmatch(r"([a-z_]+)_(\d+)", name)
    if found and found[1] in _BY_LENGTH:
        return _BY_LENGTH[found[1]].format(n=found[2])
    # A model of an older version may name a feature that is gone.
    return name.replace("_", " ").capitalize()
