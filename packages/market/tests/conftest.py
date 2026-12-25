import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture(autouse=True)
def us_market_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default, whatever the shell has set. A test that wants it open sets it itself."""
    monkeypatch.delenv("US_SAMPLE_MARKET", raising=False)
