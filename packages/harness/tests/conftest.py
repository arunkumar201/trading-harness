from __future__ import annotations

from datetime import date

import pytest
from harness.market import SyntheticProvider


@pytest.fixture(scope="session")
def demo() -> SyntheticProvider:
    provider = SyntheticProvider(end=date(2026, 12, 21))
    provider.last_session()
    return provider
