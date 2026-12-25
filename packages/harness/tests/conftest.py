from __future__ import annotations

from datetime import date

import pytest
from harness.market import SyntheticProvider


@pytest.fixture(scope="session")
def demo() -> SyntheticProvider:
    provider = SyntheticProvider(end=date(2026, 12, 21))
    provider.last_session()
    return provider


@pytest.fixture(autouse=True)
def us_market_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default, whatever the shell has set. A test that wants it open sets it itself."""
    monkeypatch.delenv("US_SAMPLE_MARKET", raising=False)
