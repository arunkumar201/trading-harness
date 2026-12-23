"""What the app already has fits the interfaces other packages are to implement."""

from __future__ import annotations

from harness.market import SyntheticProvider
from harness.ports import InstrumentSource


def test_the_market_data_provider_is_an_instrument_source(demo: SyntheticProvider) -> None:
    source: InstrumentSource = demo
    assert source.instruments()
