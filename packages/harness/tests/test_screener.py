from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pytest
from harness.market import Panel, SyntheticProvider
from harness.screener import ScreenerRow, ScreenFilters, screen, screener
from harness.testing import FrameProvider, frame
from pydantic import ValidationError

# The web app's own filters read the same file, in features/screener/screen.test.ts.
CASES = json.loads((Path(__file__).parent / "screen_cases.json").read_text())


def test_figures_worked_out_by_hand() -> None:
    # Seven times +2 and -1. Mean gain 14/14 = 1, mean loss 7/14 = 0.5: RSI 100 x 1/1.5.
    closes = [100.0]
    for _ in range(7):
        closes += [closes[-1] + 2, closes[-1] + 1]
    (row,) = screener(FrameProvider(frame({"A": closes})), limit=10).rows
    assert (row.symbol, row.name, row.sector, row.volume) == ("A", "A", "IT", 1000)
    assert (row.last, row.change_pct) == (107, round(-100 / 108, 4))
    assert (row.high_52w, row.low_52w) == (108, 100)
    assert (row.rsi_14, row.sma_50) == (66.6667, None)

    # One more +1. Wilder: gain (13 x 1 + 1)/14 = 1, loss 13 x 0.5/14 = 0.464286.
    (row,) = screener(FrameProvider(frame({"A": [*closes, 108]})), limit=10).rows
    assert row.rsi_14 == 68.2927


def test_average_needs_fifty_sessions_and_rsi_fifteen() -> None:
    def last(closes: list[float]) -> tuple[float | None, float | None]:
        (row,) = screener(FrameProvider(frame({"A": closes})), limit=1).rows
        return row.rsi_14, row.sma_50

    rising = [float(100 + i) for i in range(60)]
    assert last(rising) == (100, 134.5)  # the mean of 110 to 159
    assert last(rising[:49]) == (100, None)
    assert last(rising[:14]) == (None, None)
    assert last([5.0] * 50) == (50, 5)


def test_the_year_leaves_out_older_prices() -> None:
    # 270 weekdays are 377 days, so the first prices are over a year old.
    closes = [100.0] * 270
    closes[0], closes[1], closes[20], closes[30] = 500, 1, 300, 50
    provider = FrameProvider(frame({"A": closes}))
    (row,) = screener(provider, limit=1).rows
    assert (row.high_52w, row.low_52w) == (300, 50)


def test_skipped_days_and_stocks_without_a_usable_price() -> None:
    nan = float("nan")
    data = screener(
        FrameProvider(
            frame({"GAP": [100, nan, 110], "GONE": [100, 101, nan], "NEW": [nan, nan, 7]})
        ),
        limit=10,
    )
    assert [(r.symbol, r.change_pct) for r in data.rows] == [("GAP", 10)]
    assert data.total == 1
    assert data.meta.issues == ["No usable price history for GONE, NEW."]


def test_days_without_a_trade_count_for_no_figure() -> None:
    nan = float("nan")
    closes = [100 + (7 * i) % 13 + i / 10 for i in range(60)]
    gaps = list(closes)
    for place in (0, 5, 5, 31, 62):  # before the listing, and days in a row
        gaps.insert(place, nan)
    late = [nan] * 45 + closes[-20:]
    provider = FrameProvider(frame({"GAPS": gaps, "FULL": [nan] * 5 + closes, "LATE": late}))
    with_gaps, full, new = screener(provider, limit=10).rows
    assert with_gaps.model_dump(exclude={"symbol", "name"}) == full.model_dump(
        exclude={"symbol", "name"}
    )
    (alone,) = screener(FrameProvider(frame({"LATE": closes[-20:]})), limit=1).rows
    assert (new.rsi_14, new.sma_50, new.volume_ratio) == (alone.rsi_14, None, None)


def test_later_prices_change_nothing() -> None:
    class Unfinished(FrameProvider):
        """Holds rows after the newest finished session."""

        def last_session(self) -> date:
            day: date = self.close.index[59].date()
            return day

    closes = frame(100 + np.random.default_rng(1).normal(size=(80, 3)).cumsum(axis=0))
    assert screener(Unfinished(closes), limit=9) == screener(
        FrameProvider(closes.iloc[:60]), limit=9
    )


def test_pages_of_the_sample(demo: SyntheticProvider) -> None:
    everything = screener(demo, limit=100)
    assert (len(everything.rows), everything.total) == (40, 40)
    assert everything.meta.synthetic
    page = screener(demo, limit=15, offset=30)
    assert (page.rows, page.total) == (everything.rows[30:], 40)
    assert screener(demo, limit=15, offset=40).rows == []
    row = everything.rows[0]
    bars, _ = demo.bars(row.symbol)
    assert (row.last, row.volume) == (bars[-1].close, bars[-1].volume)
    assert row.sma_50 == pytest.approx(sum(b.close for b in bars[-50:]) / 50, abs=1e-4)


def test_volume_against_the_twenty_sessions_before() -> None:
    class Volumes(FrameProvider):
        def _panel(self) -> Panel:
            panel = super()._panel()
            counts = np.arange(1, len(panel["close"]) + 1) * 100.0
            panel["volume"] = panel["close"].mul(0).add(counts, axis=0)
            return panel

    def ratio(closes: list[float]) -> float | None:
        (row,) = screener(Volumes(frame({"A": closes})), limit=1).rows
        return row.volume_ratio

    # 2200 against the mean of 200 to 2100, which leaves the first session out.
    assert ratio([100.0] * 22) == round(2200 / 1150, 4)
    assert ratio([100.0] * 21) == 2.0
    assert ratio([100.0] * 20) is None
    # A session without a price in it is no session: 2200 against 100 to 2100 without 500.
    assert ratio([100.0] * 4 + [float("nan")] + [100.0] * 17) == round(2200 / 1130, 4)


def test_only_made_up_prices_have_a_delivery_share_and_flows(demo: SyntheticProvider) -> None:
    made_up = screener(demo, limit=100)
    assert made_up.meta.synthetic and made_up.flows is not None
    assert all(row.delivery_pct is not None for row in made_up.rows)
    assert screener(demo, limit=100) == made_up

    real = screener(FrameProvider(frame({"A": [100.0] * 30})), limit=1)
    assert (real.rows[0].delivery_pct, real.flows) == (None, None)


@pytest.mark.parametrize("case", CASES["cases"])
def test_the_filters_of_the_screen(case: dict[str, object]) -> None:
    rows = [ScreenerRow.model_validate(row) for row in CASES["rows"]]
    found, sort = screen(rows, ScreenFilters.model_validate(case["filters"]))
    assert [row.symbol for row in found] == case["symbols"]
    assert sort.model_dump() == case["sort"]


def test_filters_that_no_stock_can_match_are_refused() -> None:
    for pair in (["gainers", "losers"], ["overbought", "oversold"]):
        with pytest.raises(ValidationError, match="no stock can match both"):
            ScreenFilters.model_validate({"presets": pair})
    filters = ScreenFilters(text=" tata ", sector="IT", presets=["near_high", "near_high"])
    assert filters.labels == ['"tata"', "IT", "Near 52w high"]


def test_an_empty_sector_is_no_filter() -> None:
    assert ScreenFilters(sector="  ").sector is None
