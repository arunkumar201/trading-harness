"""Shared fixtures and sys.path setup for all tests."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

# Ensure agent/ is on sys.path so imports like `backtest.*` and `src.*` work.
# Changed from upstream: the tests sit beside agent/, not inside it, and the fixtures for
# upstream's config, data gateway and live ledgers are gone with those modules.
AGENT_DIR = Path(__file__).resolve().parent.parent / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))


@pytest.fixture(autouse=True)
def _isolated_environment(tmp_path, monkeypatch):
    """Keep the loader cache and settings of one test, and of this machine, out of others."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    for name in [n for n in os.environ if n.startswith("VIBE_TRADING_")]:
        monkeypatch.delenv(name)
