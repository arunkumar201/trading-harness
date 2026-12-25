"""Sample market data: one repeatable market, and one recorded day with planted faults.

Everything here is made up and says so: quotes are ``SIMULATED`` and sources are ``synthetic``.

``recorded_day/ticks.jsonl`` is the day as a feed would have delivered it, and
``recorded_day/faults.txt`` lists what is wrong with it. To make both again, run
``python -m harness.sample``.
"""

from harness.sample.day import (
    DAY,
    RECORDED_DAY,
    RECORDED_FAULTS,
    Fault,
    read_trades,
    recorded_day,
)
from harness.sample.market import SampleMarket
from harness.sample.replay import ReplayQuotes
from harness.sample.trades import SEED, Trade
from harness.sample.us import UsSampleMarket

__all__ = [
    "DAY",
    "RECORDED_DAY",
    "RECORDED_FAULTS",
    "SEED",
    "Fault",
    "ReplayQuotes",
    "SampleMarket",
    "Trade",
    "UsSampleMarket",
    "read_trades",
    "recorded_day",
]
