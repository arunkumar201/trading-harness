from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))  # tests run in importlib mode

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
