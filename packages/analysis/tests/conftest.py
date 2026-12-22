from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest
from harness.market import SyntheticProvider

sys.path.insert(0, str(Path(__file__).parent))  # tests run in importlib mode


@pytest.fixture(scope="session")
def provider() -> SyntheticProvider:
    return SyntheticProvider(end=date(2026, 12, 18))
