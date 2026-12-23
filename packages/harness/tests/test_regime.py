from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import numpy as np
import pytest
from harness.connectors import MarketConnector
from harness.market import SyntheticProvider
from harness.regime import MIN_SESSIONS, market_regime
from harness.testing import FrameProvider, frame
from harness.tools import ToolRegistry


def _prices(moves: Sequence[float] | np.ndarray) -> FrameProvider:
    """Two stocks that make the same moves, so the index makes them too."""
    level = np.cumprod(np.r_[1.0, 1.0 + np.asarray(moves)])
    return FrameProvider(frame({"A": 100 * level, "B": 900 * level}))


def _swing(size: float, sessions: int) -> np.ndarray:
    return size * np.where(np.arange(sessions) % 2 == 0, 1.0, -1.0)


CALM = _swing(0.005, 200)


@pytest.mark.parametrize(
    ("moves", "state"),
    [
        (CALM + 0.002, "bullish"),
        (CALM - 0.002, "bearish"),
        (CALM, "sideways"),
        (np.r_[CALM, _swing(0.02, 20)], "volatile"),
        # Volatile wins over a clear trend, up or down.
        (np.r_[CALM + 0.002, _swing(0.02, 20) + 0.002], "volatile"),
        (np.r_[CALM - 0.002, _swing(0.02, 20) - 0.002], "volatile"),
    ],
)
def test_each_state(moves: np.ndarray, state: str) -> None:
    assert market_regime(_prices(moves)).state == state


def test_the_figures_behind_the_call() -> None:
    found = market_regime(_prices(np.r_[CALM, _swing(0.02, 20)]))
    # The spread of a swing of +x and -x over 20 sessions is x times the root of 20/19.
    assert found.volatility_pct == pytest.approx(2 * np.sqrt(20 / 19), abs=0.01)
    assert found.usual_volatility_pct == pytest.approx(0.5 * np.sqrt(20 / 19), abs=0.01)
    assert found.volatility_ratio == pytest.approx(4.0, abs=0.01)
    assert found.trend_pct is not None and abs(found.trend_pct) < 2
    assert (found.sessions, found.members) == (221, 2)
    assert found.meta.source == "test" and not found.meta.synthetic


def test_too_short_a_history_is_unknown() -> None:
    short = market_regime(_prices(CALM[: MIN_SESSIONS - 2]))
    assert (short.state, short.sessions) == ("unknown", MIN_SESSIONS - 1)
    assert short.trend_pct is short.volatility_pct is short.volatility_ratio is None
    assert market_regime(_prices(CALM[: MIN_SESSIONS - 1])).state != "unknown"


def test_no_data_yet_on_that_day_is_unknown() -> None:
    before = market_regime(_prices(CALM), date(2001, 1, 1))
    assert (before.state, before.sessions, before.meta.as_of) == ("unknown", 0, None)


def test_sessions_without_a_price_do_not_count_as_calm() -> None:
    provider = _prices(CALM)
    provider.close.iloc[:150] = np.nan
    assert market_regime(provider).state == "unknown"


def test_prices_that_never_move_are_sideways() -> None:
    still = market_regime(_prices(np.zeros(150)))
    assert (still.state, still.volatility_ratio) == ("sideways", None)


def test_a_past_day_never_sees_later_prices() -> None:
    crash = _prices(np.r_[CALM + 0.002, np.full(60, -0.03)])
    days = crash.close.index
    for row in (150, 200, 230):
        day = days[row].date()
        as_it_was = market_regime(FrameProvider(crash.close.iloc[: row + 1]))
        looking_back = market_regime(crash, day)
        assert looking_back.meta.as_of == day
        # Only the note on companies that no longer trade is added.
        assert looking_back.meta.issues and not as_it_was.meta.issues
        looking_back.meta.issues = []
        assert looking_back == as_it_was
    assert market_regime(crash, days[200].date()).state == "bullish"
    assert market_regime(crash).state != "bullish"


def test_a_day_off_uses_the_session_before(demo: SyntheticProvider) -> None:
    saturday = market_regime(demo, date(2026, 12, 19))
    assert saturday == market_regime(demo, date(2026, 12, 18))
    assert saturday.meta.as_of == date(2026, 12, 18)
    assert market_regime(demo, date(2030, 1, 1)) == market_regime(demo)


async def test_the_tool_says_the_state_and_marks_sample_prices(demo: SyntheticProvider) -> None:
    registry = ToolRegistry([MarketConnector(demo)])
    result = await registry.run("get_market_regime", {"as_of": "2026-06-30"})
    assert result.synthetic and result.as_of == "2026-06-30"
    assert result.data["state"] in result.summary
    unknown = await registry.run("get_market_regime", {"as_of": "2001-01-01"})
    assert unknown.data["state"] == "unknown" and unknown.as_of is None
