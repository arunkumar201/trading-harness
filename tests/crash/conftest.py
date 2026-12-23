"""Options of the crash test."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--kills", type=int, default=10, help="how often to kill core in one day")
    parser.addoption("--seed", type=int, default=54, help="for the moments of the kills")
