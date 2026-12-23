"""``core`` as the app runs it, on sample prices, but always on the same trading day.

With the real clock its orders would be refused whenever the tests run on a weekend or a holiday.
"""

from __future__ import annotations

import asyncio
import sys
from datetime import date

from harness.market import SyntheticProvider
from harness.testing import SessionClock
from harness_api.core.service import serve
from harness_api.settings import Settings

if __name__ == "__main__":
    prices = SyntheticProvider(end=date(2026, 12, 18))
    sys.exit(asyncio.run(serve(Settings(), prices, clock=SessionClock(prices))))
