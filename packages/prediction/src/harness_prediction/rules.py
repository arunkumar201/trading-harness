"""What passing means. Written in docs/models/pass-rules.md before any run on real prices.

A test keeps that file and these numbers the same, so that a change shows in both.
"""

MIN_TEST_SESSIONS = 250
MIN_BLOCKS = 20
"""A range over fewer blocks of sessions than this is far too narrow."""
BLOCK_HORIZONS = 2
"""Sessions in a block, in horizons."""
CONFIDENCE = 0.9
MAX_CALIBRATION_ERROR = 0.05
MOST_STOCKS = 200
# Renamed stocks are not joined to their old prices yet, so nothing can pass. Set this only in the
# change that joins them in ``universe.most_traded`` and ``as_of.market_data``.
RENAMES_JOINED = False


def sessions_needed(horizon: int) -> int:
    """Test sessions without which a horizon has not enough history."""
    return max(MIN_TEST_SESSIONS, MIN_BLOCKS * BLOCK_HORIZONS * horizon)
