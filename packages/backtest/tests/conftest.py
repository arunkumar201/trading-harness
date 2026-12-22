from __future__ import annotations

from datetime import date

import pytest
from harness.market import SyntheticProvider


@pytest.fixture(scope="session")
def source() -> SyntheticProvider:
    return SyntheticProvider(seed=11, end=date(2025, 6, 30), years=2)
