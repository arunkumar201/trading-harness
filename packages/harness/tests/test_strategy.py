from datetime import timedelta

import pytest
from harness.strategy import BarView, LaterBar
from harness.testing import FrameProvider, frame

PRICES = {"A": [100.0, 101.0, 102.0, 103.0]}


def test_asking_for_a_later_bar_is_an_error() -> None:
    bars = BarView(FrameProvider(frame(PRICES), visible=4), session=frame(PRICES).index[1].date())
    later = bars.session + timedelta(days=1)

    for ask in (
        lambda: bars.panel(["A"], end=later),
        lambda: bars.panel(["A"], start=later),
        lambda: bars.bars("A", end=later),
        lambda: bars.bars("A", start=later),
    ):
        with pytest.raises(LaterBar):
            ask()


def test_the_newest_bar_shown_is_the_session() -> None:
    bars = BarView(FrameProvider(frame(PRICES)), session=frame(PRICES).index[1].date())

    assert bars.panel(["A"])["close"]["A"].tolist() == [100.0, 101.0]
    assert [b.close for b in bars.bars("A")] == [100.0, 101.0]
    assert [b.close for b in bars.bars("A", end=bars.session)] == [100.0, 101.0]


def test_a_view_that_is_kept_does_not_show_later_bars() -> None:
    provider = FrameProvider(frame(PRICES), visible=2)
    bars = BarView(provider)
    provider.advance()

    assert bars.panel(["A"])["close"]["A"].tolist() == [100.0, 101.0]
    assert BarView(provider).panel(["A"])["close"]["A"].tolist() == [100.0, 101.0, 102.0]
